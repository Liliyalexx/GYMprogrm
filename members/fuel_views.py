"""Fuel nutrition tracker — views.

Fuel is the rebuilt nutrition page for members (Bella). It lives at the same
URL as the old Nutrition Log (/members/nutrition/, url name
'members:nutrition_log') so the bottom-nav Nutrition tab and the dashboard
"Log Food" card keep working. The old NutritionLog rows (Alex chat logging)
are still counted in the day totals and shown on the page.
"""

import json
import uuid
from datetime import date, timedelta

from django.contrib import messages
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .ai import analyse_meal_photo
from . import oura as oura_api
from .fuel import (
    DAY_TYPE_LABELS, cheat_status, check_milestones, day_totals, day_type_for,
    fuel_targets, get_fuel_profile, lookup_barcode, match_food_item,
    milestone_text, parse_voice_food, points_and_streak, recent_foods,
    week_bounds, week_summary, weekly_coach_note,
)
from .models import (
    FoodItem, FuelCustomFood, FuelDay, FuelMeal, FuelMilestone, FuelRecipe,
    FuelRecipeIngredient, FuelWeight, NutritionLog, OuraConnection, OuraDay,
)
from .views import fuel_member_required


def _parse_float(value, default=0.0):
    # Accept both 57.9 and 57,9 — phone keyboards differ by locale.
    try:
        return float(str(value).strip().replace(',', '.'))
    except (TypeError, ValueError, AttributeError):
        return default


def _tips_for(member, totals, targets, meals):
    """End-of-day tips: shake (only if none today), egg whites, carbs."""
    tips = []
    if not targets:
        return tips
    protein_left = targets['protein'] - totals['protein']
    had_shake = any(m.is_shake for m in meals)
    if protein_left > 0:
        if not had_shake:
            tips.append(
                'You still need %s g of protein today — a protein shake is the '
                'fastest way to close the gap.' % ('%g' % round(protein_left)))
        tips.append(
            'A couple of egg whites add about 7 g of protein with almost no calories.')
    if totals['carbs'] < targets['carbs']:
        tips.append(
            'You are a bit short on carbs today — a banana or a slice of bread '
            'will help, especially on training days.')
    if not tips:
        tips.append('Protein goal reached for today — great job!')
    return tips


def _weight_chart(member):
    """Last 14 weight entries as chart bars (oldest first).

    Bars carry the keys the Fuel template renders: height_pct, is_today,
    label, weight.
    """
    today = date.today()
    entries = list(FuelWeight.objects.filter(member=member).order_by('date'))
    entries = entries[-14:]
    if not entries:
        return [], None
    weights = [float(e.weight_kg) for e in entries]
    low, high = min(weights), max(weights)
    span = (high - low) or 1
    bars = [{
        'label': e.date.strftime('%b %d'),
        'weight': float(e.weight_kg),
        'height_pct': round(15 + 85 * (float(e.weight_kg) - low) / span),
        'is_today': e.date == today,
    } for e in entries]
    return bars, entries[-1]


@fuel_member_required
def fuel_home(request):
    member = request.user.member
    profile = get_fuel_profile(member)
    today = date.today()

    selected_date = request.GET.get('date', str(today))
    try:
        selected_date = date.fromisoformat(selected_date)
    except ValueError:
        selected_date = today
    if selected_date > today:
        selected_date = today

    if request.method == 'POST' and 'day_type' in request.POST:
        day_type = request.POST.get('day_type', 'rest')
        if day_type in DAY_TYPE_LABELS:
            FuelDay.objects.update_or_create(
                member=member, date=selected_date, defaults={'day_type': day_type})
        return redirect(f"{request.path}?date={selected_date.isoformat()}")

    day_type = day_type_for(member, selected_date)
    targets = fuel_targets(member, day_type, profile.goal_direction)
    data = day_totals(member, selected_date)
    totals = data['totals']
    meal_slots = [
        ('Breakfast', data['by_type'].get('breakfast', [])),
        ('Lunch', data['by_type'].get('lunch', [])),
        ('Dinner', data['by_type'].get('dinner', [])),
        ('Snack', data['by_type'].get('snack', [])),
    ]
    points = points_and_streak(member, today)
    cheat = cheat_status(member, selected_date)
    bars, latest_weight = _weight_chart(member)
    today_weight_logged = FuelWeight.objects.filter(member=member, date=today).exists()
    # Milestones are model instances with a .text attribute attached, so the
    # template can use both m.pk (dismiss form) and m.text.
    milestones = []
    for m in FuelMilestone.objects.filter(member=member, dismissed=False).order_by('-created_at'):
        m.text = milestone_text(member, m)
        milestones.append(m)
    coach_note = weekly_coach_note(member, today) if selected_date == today else None

    protein_left = max(0, (targets['protein'] if targets else 0) - totals['protein'])
    protein_pct = 0
    if targets and targets['protein']:
        protein_pct = min(100, round(totals['protein'] / targets['protein'] * 100))

    def _pct(value, target):
        if not target:
            return 0
        return min(100, round(value / target * 100))

    # Points shown in the header: today + this week (Mon-Sun).
    monday, sunday = week_bounds(today)
    week_meals = FuelMeal.objects.filter(member=member, date__gte=monday, date__lte=sunday)
    week_weighins = FuelWeight.objects.filter(
        member=member, date__gte=monday, date__lte=sunday).values('date').distinct().count()
    week_full_days = 0
    for d in week_meals.values_list('date', flat=True).distinct():
        types = set(FuelMeal.objects.filter(member=member, date=d)
                    .values_list('meal_type', flat=True))
        if {'breakfast', 'lunch', 'dinner'} <= types:
            week_full_days += 1
    total_points = week_meals.count() * 10 + week_weighins * 10 + week_full_days * 20
    today_types = set(FuelMeal.objects.filter(member=member, date=today)
                      .values_list('meal_type', flat=True))
    points_today = (FuelMeal.objects.filter(member=member, date=today).count() * 10
                    + (10 if today_weight_logged else 0)
                    + (20 if {'breakfast', 'lunch', 'dinner'} <= today_types else 0))

    selected_weight = FuelWeight.objects.filter(member=member, date=selected_date).first()
    current_weight = float(latest_weight.weight_kg) if latest_weight else None

    return render(request, 'members/fuel.html', {
        'member': member,
        'profile': profile,
        'today': today,
        'selected_date': selected_date,
        'is_today': selected_date == today,
        'prev_date': selected_date - timedelta(days=1),
        'next_date': selected_date + timedelta(days=1),
        'day_type': day_type,
        'day_types': list(DAY_TYPE_LABELS.items()),
        'day_label': DAY_TYPE_LABELS[day_type],
        'targets': targets,
        'totals': totals,
        'protein_eaten': totals['protein'],
        'protein_remaining': protein_left,
        'protein_pct': protein_pct,
        'calories_pct': _pct(totals['calories'], targets['calories']) if targets else 0,
        'carbs_pct': _pct(totals['carbs'], targets['carbs']) if targets else 0,
        'fat_pct': _pct(totals['fat'], targets['fat']) if targets else 0,
        'meals_by_type': meal_slots,
        'alex_meals': data['alex_logs'],
        'tips': ' '.join(_tips_for(member, totals, targets, data['meals'])),
        'cheat': cheat,
        'week_view': week_summary(member, today),
        'cheat_used_this_week': cheat['used'],
        'next_cheat_monday': cheat['week_end'] + timedelta(days=1),
        'weight_chart': bars,
        'latest_weight': latest_weight,
        'current_weight': current_weight,
        'today_weight': float(selected_weight.weight_kg) if selected_weight else None,
        'goal_weight': profile.goal_weight_kg,
        'today_weight_logged': today_weight_logged,
        'points': points['points'],
        'points_today': points_today,
        'total_points': total_points,
        'streak': points['streak'],
        'streak_days': points['streak'],
        'milestones': milestones,
        'coach_note': coach_note,
        'food_items': list(FoodItem.objects.all()),
        'recent_foods': recent_foods(member),
        'custom_foods': list(FuelCustomFood.objects.filter(member=member)),
        'recipes': list(FuelRecipe.objects.filter(member=member)
                        .prefetch_related('ingredients')),
        'oura_configured': oura_api.configured(),
        'oura_connected': OuraConnection.objects.filter(member=member).exists(),
        'oura_today': OuraDay.objects.filter(member=member, date=selected_date).first(),
        'oura_week': list(OuraDay.objects.filter(
            member=member, date__gte=week_bounds(today)[0],
            date__lte=week_bounds(today)[1]).order_by('date')),
        'week': json.dumps([]),
    })


@fuel_member_required
@require_POST
def fuel_add_meal(request):
    member = request.user.member
    today = date.today()
    selected_date = request.POST.get('date', str(today))
    try:
        selected_date = date.fromisoformat(selected_date)
    except ValueError:
        selected_date = today
    if selected_date > today:
        selected_date = today

    meal_type = request.POST.get('meal_type', 'breakfast')
    if meal_type not in ('breakfast', 'lunch', 'dinner', 'snack'):
        meal_type = 'breakfast'
    source = request.POST.get('source', 'manual')
    food_item = None
    grams = None
    name = (request.POST.get('name') or '').strip()
    calories = _parse_float(request.POST.get('calories'))
    protein = _parse_float(request.POST.get('protein'))
    carbs = _parse_float(request.POST.get('carbs'))
    fat = _parse_float(request.POST.get('fat'))
    barcode = (request.POST.get('barcode') or '').strip()

    if source == 'food_table':
        food_item = get_object_or_404(FoodItem, pk=request.POST.get('food_id'))
        grams = _parse_float(request.POST.get('grams'))
        if grams <= 0:
            messages.error(request, 'Enter the portion weight in grams.')
            return redirect(f"/members/nutrition/?date={selected_date.isoformat()}")
        macros = food_item.macros_for(grams)
        name = food_item.name
        calories, protein, carbs, fat = (macros['calories'], macros['protein'],
                                         macros['carbs'], macros['fat'])
    elif source in ('voice', 'recent', 'quick', 'custom', 'recipe'):
        # Prefilled by the voice confirm box / recent list / quick-add /
        # my-foods / recipe forms: name + macros arrive ready to log.
        name = (request.POST.get('name') or '').strip()
        if source == 'quick' and not name:
            name = 'Quick calories'
        grams = _parse_float(request.POST.get('grams')) or None
    elif source == 'barcode':
        # Prefilled by the Open Food Facts lookup; macros are per 100 g.
        name = (request.POST.get('barcode_name') or '').strip()
        calories = _parse_float(request.POST.get('barcode_calories'))
        protein = _parse_float(request.POST.get('barcode_protein'))
        carbs = _parse_float(request.POST.get('barcode_carbs'))
        fat = _parse_float(request.POST.get('barcode_fat'))
        grams = 100.0

    if not name:
        messages.error(request, 'Enter the food name.')
        return redirect(f"/members/nutrition/?date={selected_date.isoformat()}")

    # The template checkbox sends value="1" when checked, nothing when not.
    is_cheat = bool(request.POST.get('is_cheat'))
    cheat_blocked = False
    if is_cheat:
        if cheat_status(member, selected_date)['used']:
            is_cheat = False
            cheat_blocked = True

    FuelMeal.objects.create(
        member=member,
        date=selected_date,
        meal_type=meal_type,
        food_name=name,
        food_item=food_item,
        grams=grams,
        calories=calories,
        protein_g=protein,
        carbs_g=carbs,
        fat_g=fat,
        is_cheat=is_cheat,
        is_shake=request.POST.get('is_shake') == 'on',
        barcode=barcode,
        photo=request.FILES.get('photo'),
        source=source if source in (
            'food_table', 'manual', 'barcode', 'voice', 'recent', 'quick',
            'custom', 'recipe') else 'manual',
    )
    if cheat_blocked:
        messages.warning(
            request,
            'You already had your cheat meal this week — saved as a regular meal. +10 points')
    else:
        messages.success(request, 'Meal logged +10 points')
    return redirect(f"/members/nutrition/?date={selected_date.isoformat()}")


@fuel_member_required
@require_POST
def fuel_delete_meal(request, meal_id):
    member = request.user.member
    meal = get_object_or_404(FuelMeal, pk=meal_id, member=member)
    meal_date = meal.date
    meal.delete()
    messages.success(request, 'Meal removed.')
    return redirect(f"/members/nutrition/?date={meal_date.isoformat()}")


# ---------------------------------------------------------------------------
# Photo meal logging — snap the plate, Claude recognises the foods,
# the user confirms (or corrects) each one, one tap logs the meal.
# The AI result is NEVER logged directly: grams and macros are estimates,
# and the confirm step is what makes them trustworthy.
# ---------------------------------------------------------------------------

MAX_PHOTO_BYTES = 8 * 1024 * 1024


def _parse_meal_date(request, today):
    """Date from POST, clamped to today (shared by the meal endpoints)."""
    try:
        selected_date = date.fromisoformat(request.POST.get('date', str(today)))
    except ValueError:
        selected_date = today
    return min(selected_date, today)


def _parse_meal_type(request):
    meal_type = request.POST.get('meal_type', 'lunch')
    return meal_type if meal_type in ('breakfast', 'lunch', 'dinner', 'snack') else 'lunch'


@fuel_member_required
@require_POST
def fuel_photo_analyse(request):
    """Recognise foods on an uploaded plate photo; show the confirm page.

    The photo is saved first (fuel_meals/tmp/) so the confirm step can
    attach it to the logged meals. Any failure — no photo, bad file, AI
    error, or no food visible — still renders the confirm page with a
    blank editable row, so the user can always add the meal manually
    with the photo attached. Never a dead end, never a crash.
    """
    member = request.user.member
    today = date.today()
    selected_date = _parse_meal_date(request, today)
    meal_type = _parse_meal_type(request)
    is_cheat = bool(request.POST.get('is_cheat'))
    photo = request.FILES.get('photo_ai') or request.FILES.get('photo')
    if not photo:
        messages.error(request, 'Take a photo of your plate first.')
        return redirect(f"/members/nutrition/?date={selected_date.isoformat()}")
    if not (photo.content_type or '').startswith('image/'):
        messages.error(request, 'That file is not a photo.')
        return redirect(f"/members/nutrition/?date={selected_date.isoformat()}")
    if photo.size and photo.size > MAX_PHOTO_BYTES:
        messages.error(request, 'That photo is too big (max 8 MB).')
        return redirect(f"/members/nutrition/?date={selected_date.isoformat()}")

    data = photo.read()
    ext = '.jpg'
    if (photo.content_type or '') == 'image/png':
        ext = '.png'
    elif (photo.content_type or '') == 'image/webp':
        ext = '.webp'
    photo_path = default_storage.save(
        'fuel_meals/tmp/%s%s' % (uuid.uuid4().hex, ext), ContentFile(data))

    result = analyse_meal_photo(data, photo.content_type or 'image/jpeg')
    items = []
    for entry in result['items']:
        item = dict(entry)
        food_item = match_food_item(entry['name'])
        item['food_item_id'] = None
        item['from_table'] = False
        item['estimated'] = True
        if food_item:
            # Prefer the food table's macros for consistency with manual logs.
            macros = food_item.macros_for(entry['grams'])
            item.update({'kcal': macros['calories'], 'protein': macros['protein'],
                         'carbs': macros['carbs'], 'fat': macros['fat']})
            item['food_item_id'] = food_item.id
            item['from_table'] = True
            item['estimated'] = False
        items.append(item)

    error = result.get('error')
    if not error and not items:
        error = ("I couldn't spot any food in this photo — add the items "
                 "manually below, or take a clearer photo of the plate.")
    return render(request, 'members/fuel_photo_confirm.html', {
        'member': member,
        'selected_date': selected_date,
        'meal_type': meal_type,
        'is_cheat': is_cheat,
        'photo_path': photo_path,
        'photo_url': default_storage.url(photo_path),
        'items': items,
        'error': error,
    })


@fuel_member_required
@require_POST
def fuel_photo_confirm(request):
    """Log the confirmed photo items as normal FuelMeal rows (source='photo_ai')."""
    member = request.user.member
    today = date.today()
    selected_date = _parse_meal_date(request, today)
    meal_type = _parse_meal_type(request)
    is_cheat = bool(request.POST.get('is_cheat'))

    # Only accept photo paths this feature generated itself.
    photo_path = (request.POST.get('photo_path') or '').strip()
    if not (photo_path.startswith('fuel_meals/tmp/')
            and default_storage.exists(photo_path)):
        photo_path = ''

    names = request.POST.getlist('item_name')
    grams_list = request.POST.getlist('item_grams')
    kcal_list = request.POST.getlist('item_kcal')
    protein_list = request.POST.getlist('item_protein')
    carbs_list = request.POST.getlist('item_carbs')
    fat_list = request.POST.getlist('item_fat')
    food_ids = request.POST.getlist('item_food_id')

    def _num(values, index, default=0.0):
        try:
            return float(values[index])
        except (IndexError, TypeError, ValueError):
            return default

    cheat_blocked = False
    if is_cheat and cheat_status(member, selected_date)['used']:
        is_cheat = False
        cheat_blocked = True

    created = 0
    for i, raw_name in enumerate(names):
        name = (raw_name or '').strip()
        if not name:
            continue
        grams = _num(grams_list, i)
        food_item = None
        fid = food_ids[i] if i < len(food_ids) else ''
        if fid:
            try:
                food_item = FoodItem.objects.get(pk=int(fid))
            except (ValueError, FoodItem.DoesNotExist):
                food_item = None
        FuelMeal.objects.create(
            member=member,
            date=selected_date,
            meal_type=meal_type,
            food_name=name[:200],
            food_item=food_item,
            grams=grams if grams > 0 else None,
            calories=max(0.0, _num(kcal_list, i)),
            protein_g=max(0.0, _num(protein_list, i)),
            carbs_g=max(0.0, _num(carbs_list, i)),
            fat_g=max(0.0, _num(fat_list, i)),
            is_cheat=is_cheat,
            barcode='',
            photo=photo_path or None,
            source='photo_ai',
        )
        created += 1

    if created == 0:
        messages.error(request, 'Nothing to log — add at least one food.')
        return redirect(f"/members/nutrition/?date={selected_date.isoformat()}")
    if cheat_blocked:
        messages.warning(
            request,
            'You already had your cheat meal this week — saved as regular meals. +%s points'
            % (created * 10))
    else:
        messages.success(
            request,
            'Logged %s food%s from your photo +%s points'
            % (created, 's' if created != 1 else '', created * 10))
    return redirect(f"/members/nutrition/?date={selected_date.isoformat()}")


@fuel_member_required
def fuel_barcode_lookup(request):
    """JSON lookup for the add-meal barcode field (Open Food Facts)."""
    code = request.GET.get('code', '')
    return JsonResponse(lookup_barcode(code))


@fuel_member_required
@require_POST
def fuel_add_weight(request):
    member = request.user.member
    today = date.today()
    weight_date = request.POST.get('date', str(today))
    try:
        weight_date = date.fromisoformat(weight_date)
    except ValueError:
        weight_date = today
    if weight_date > today:
        weight_date = today
    weight = _parse_float(request.POST.get('weight_kg'), default=None)
    if not weight or not (20 <= weight <= 300):
        messages.error(request, 'Enter your weight in kg, e.g. 57.9 or 57,9.')
        return redirect('/members/nutrition/')

    prev = (FuelWeight.objects.filter(member=member)
            .exclude(date=weight_date).order_by('-date').first())
    prev_weight = float(prev.weight_kg) if prev else None
    FuelWeight.objects.update_or_create(
        member=member, date=weight_date, defaults={'weight_kg': weight})
    latest = (FuelWeight.objects.filter(member=member)
              .order_by('-date').first())
    if latest and latest.date == weight_date:
        member.weight_kg = weight
        member.save(update_fields=['weight_kg'])
    new_milestones = check_milestones(member, prev_weight, weight)
    if new_milestones:
        messages.success(request, 'Weight logged +10 points — %s'
                         % milestone_text(member, new_milestones[-1]))
    else:
        messages.success(request, 'Weight logged +10 points')
    return redirect(f"/members/nutrition/?date={weight_date.isoformat()}")


@fuel_member_required
@require_POST
def fuel_dismiss_milestone(request, pk):
    member = request.user.member
    milestone = get_object_or_404(FuelMilestone, pk=pk, member=member)
    milestone.dismissed = True
    milestone.save(update_fields=['dismissed'])
    return redirect('/members/nutrition/')


@fuel_member_required
def fuel_history(request):
    member = request.user.member
    today = date.today()
    days = []
    for i in range(30):
        d = today - timedelta(days=i)
        data = day_totals(member, d)
        totals = data['totals']
        if not data['meals'] and not data['alex_logs']:
            continue
        profile = get_fuel_profile(member)
        targets = fuel_targets(member, day_type_for(member, d), profile.goal_direction)
        days.append({
            'date': d,
            'day_type': day_type_for(member, d),
            'totals': totals,
            'targets': targets,
            'cheat_used': cheat_status(member, d)['used'],
        })
    return render(request, 'members/fuel_history.html', {
        'member': member, 'days': days,
    })


@fuel_member_required
def fuel_profile(request):
    member = request.user.member
    profile = get_fuel_profile(member)
    if request.method == 'POST':
        try:
            goal = _parse_float(request.POST.get('goal_weight_kg'))
            if goal > 0:
                profile.goal_weight_kg = goal
        except (TypeError, ValueError):
            pass
        direction = request.POST.get('goal_direction', 'loss')
        if direction in ('loss', 'gain'):
            profile.goal_direction = direction
        profile.save()
        messages.success(request, 'Fuel goal updated.')
        return redirect('members:fuel_profile')
    targets = fuel_targets(member, 'rest', profile.goal_direction)
    return render(request, 'members/fuel_profile.html', {
        'member': member,
        'profile': profile,
        'targets': targets,
    })


# ---------------------------------------------------------------------------
# Lose It-inspired extras (Dec 2026): voice entry, my foods, recipes, Oura.
# ---------------------------------------------------------------------------

@fuel_member_required
@require_POST
def fuel_voice_parse(request):
    """JSON: spoken/typed food text -> confirmable proposal (never logs)."""
    member = request.user.member
    transcript = (request.POST.get('transcript') or '').strip()
    proposal = parse_voice_food(member, transcript)
    if proposal is None:
        return JsonResponse({'found': False,
                             'error': 'Say the food, e.g. "one egg".'})
    proposal['found'] = True
    return JsonResponse(proposal)


@fuel_member_required
@require_POST
def fuel_custom_food_create(request):
    """Create New Food: save to My foods, optionally log it right away."""
    member = request.user.member
    today = date.today()
    selected_date = _parse_meal_date(request, today)
    name = (request.POST.get('name') or '').strip()[:200]
    if not name:
        messages.error(request, 'Give your food a name.')
        return redirect(f"/members/nutrition/?date={selected_date.isoformat()}")
    food, _ = FuelCustomFood.objects.update_or_create(
        member=member, name=name,
        defaults={
            'serving_label': (request.POST.get('serving_label') or '1 serving').strip()[:60],
            'calories': max(0.0, _parse_float(request.POST.get('calories'))),
            'protein_g': max(0.0, _parse_float(request.POST.get('protein'))),
            'carbs_g': max(0.0, _parse_float(request.POST.get('carbs'))),
            'fat_g': max(0.0, _parse_float(request.POST.get('fat'))),
        })
    if request.POST.get('log_now'):
        FuelMeal.objects.create(
            member=member, date=selected_date,
            meal_type=_parse_meal_type(request), food_name=food.name,
            calories=food.calories, protein_g=food.protein_g,
            carbs_g=food.carbs_g, fat_g=food.fat_g, source='custom')
        messages.success(request, 'Saved to My foods and logged +10 points')
    else:
        messages.success(request, 'Saved to My foods.')
    return redirect(f"/members/nutrition/?date={selected_date.isoformat()}")


@fuel_member_required
@require_POST
def fuel_recipe_create(request):
    """Create Recipe from ingredient rows (name/grams/macros per row)."""
    member = request.user.member
    today = date.today()
    selected_date = _parse_meal_date(request, today)
    name = (request.POST.get('name') or '').strip()[:200]
    servings = _parse_float(request.POST.get('servings'), default=1) or 1
    names = request.POST.getlist('ing_name')
    if not name or not any((n or '').strip() for n in names):
        messages.error(request, 'Give the recipe a name and at least one ingredient.')
        return redirect(f"/members/nutrition/?date={selected_date.isoformat()}")
    recipe = FuelRecipe.objects.create(
        member=member, name=name, servings=max(0.25, servings))

    def _col(key, i):
        values = request.POST.getlist(key)
        return max(0.0, _parse_float(values[i])) if i < len(values) else 0.0

    for i, raw in enumerate(names):
        ing_name = (raw or '').strip()[:200]
        if not ing_name:
            continue
        FuelRecipeIngredient.objects.create(
            recipe=recipe, name=ing_name,
            grams=_col('ing_grams', i) or None,
            calories=_col('ing_calories', i), protein_g=_col('ing_protein', i),
            carbs_g=_col('ing_carbs', i), fat_g=_col('ing_fat', i))
    messages.success(request, 'Recipe saved — log a serving any time.')
    return redirect(f"/members/nutrition/?date={selected_date.isoformat()}")


@fuel_member_required
@require_POST
def fuel_recipe_log(request, recipe_id):
    member = request.user.member
    today = date.today()
    selected_date = _parse_meal_date(request, today)
    recipe = get_object_or_404(FuelRecipe, pk=recipe_id, member=member)
    servings = _parse_float(request.POST.get('servings'), default=1) or 1
    per = recipe.per_serving()
    FuelMeal.objects.create(
        member=member, date=selected_date,
        meal_type=_parse_meal_type(request),
        food_name=recipe.name if servings == 1
        else '%s (%s servings)' % (recipe.name, '%g' % servings),
        calories=round(per['calories'] * servings),
        protein_g=round(per['protein'] * servings, 1),
        carbs_g=round(per['carbs'] * servings, 1),
        fat_g=round(per['fat'] * servings, 1),
        source='recipe')
    messages.success(request, 'Recipe logged +10 points')
    return redirect(f"/members/nutrition/?date={selected_date.isoformat()}")


@fuel_member_required
def fuel_oura_connect(request):
    """Start Oura OAuth2 for this member's own Oura account."""
    if not oura_api.configured():
        messages.error(request, 'Oura connection is not set up on the site yet.')
        return redirect('/members/nutrition/')
    url, state = oura_api.authorize_url(request)
    request.session['oura_oauth_state'] = state
    return redirect(url)


@fuel_member_required
def fuel_oura_callback(request):
    member = request.user.member
    expected = request.session.pop('oura_oauth_state', None)
    if not expected or request.GET.get('state') != expected:
        messages.error(request, 'Oura connection was not completed. Please try again.')
        return redirect('/members/nutrition/')
    code = request.GET.get('code')
    if not code:
        messages.error(request, 'Oura connection was cancelled.')
        return redirect('/members/nutrition/')
    try:
        oura_api.exchange_code(request, member, code)
    except Exception:
        messages.error(request, 'Oura connection failed. Please try again.')
        return redirect('/members/nutrition/')
    ok, error = oura_api.sync_member(member)
    if ok:
        messages.success(request, 'Oura connected — steps, sleep and readiness are in Fuel.')
    else:
        messages.warning(request, 'Oura connected, but sync needs another try: ' + error)
    return redirect('/members/nutrition/')


@fuel_member_required
@require_POST
def fuel_oura_sync(request):
    ok, error = oura_api.sync_member(request.user.member)
    if ok:
        messages.success(request, 'Oura synced.')
    else:
        messages.error(request, error)
    return redirect('/members/nutrition/')


@fuel_member_required
@require_POST
def fuel_oura_disconnect(request):
    OuraConnection.objects.filter(member=request.user.member).delete()
    messages.success(request, 'Oura disconnected. Past Oura days stay in Fuel.')
    return redirect('/members/nutrition/')
