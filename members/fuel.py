"""Fuel nutrition logic — pure helpers, no HTTP in here.

Fuel is the nutrition tracker inside GYMprogrm (member app). All UI text is
English: Bella reads Russian poorly. Body-composition statements are always
hedged ("likely", "probably", an estimate) — never presented as measured fact.
"""

import json
import urllib.error
import urllib.request
from datetime import date, timedelta

from django.db.models import Sum

# ---------------------------------------------------------------------------
# Targets — reproduce Bella's Fuel numbers exactly at 62 kg / 165 cm / 16 y.
#
#   BMR (Mifflin-St Jeor, female) = 10*62 + 6.25*165 - 5*16 - 161 = 1410
#   TDEE = BMR * factor: rest 1.45, gym 1.60, soccer 1.75
#   target kcal = round_to_50(TDEE - 400) for loss, (TDEE + 300) for gain
#   protein = round_to_10(weight * 1.8)          -> 110 g at 62 kg
#   fat = 55 g (Fuel rule, fixed)
#   carbs = round_to_5((kcal - protein*4 - fat*9) / 4)
#     rest:   (1650-440-495)/4 = 178.75 -> 180
#     gym:    (1850-440-495)/4 = 228.75 -> 230
#     soccer: (2050-440-495)/4 = 278.75 -> 280
# Targets recalculate from the member's current weight on every call.
# ---------------------------------------------------------------------------

DAY_TYPE_FACTORS = {'rest': 1.45, 'gym': 1.60, 'soccer': 1.75}
DAY_TYPE_LABELS = {'rest': 'Rest day', 'gym': 'Gym day', 'soccer': 'Soccer day'}
FUEL_FAT_G = 55


def round_to_nearest(value, step):
    return int(round(value / step) * step)


def bmr_kcal(member):
    """Mifflin-St Jeor BMR, or None when profile data is missing."""
    try:
        weight = float(member.weight_kg or 0)
        height = float(member.height_cm or 0)
        age = member.age or 0
        if not (weight and height and age):
            return None
        if member.gender == 'M':
            return 10 * weight + 6.25 * height - 5 * age + 5
        return 10 * weight + 6.25 * height - 5 * age - 161
    except (TypeError, ValueError):
        return None


def fuel_targets(member, day_type='rest', goal_direction='loss'):
    """Daily targets for one day type. Returns None if BMR cannot be computed."""
    bmr = bmr_kcal(member)
    if bmr is None:
        return None
    weight = float(member.weight_kg or 0)
    factor = DAY_TYPE_FACTORS.get(day_type, 1.45)
    tdee = bmr * factor
    if goal_direction == 'gain':
        kcal = max(1200, round_to_nearest(tdee + 300, 50))
    else:
        kcal = max(1200, round_to_nearest(tdee - 400, 50))
    protein = round_to_nearest(weight * 1.8, 10) if weight else 110
    fat = FUEL_FAT_G
    carbs = max(0, round_to_nearest((kcal - protein * 4 - fat * 9) / 4, 5))
    return {'calories': kcal, 'protein': protein, 'carbs': carbs, 'fat': fat,
            'bmr': round(bmr)}


def fuel_today_summary(member):
    """Today's Fuel progress for the dashboard banners.

    Returns None when the member has no computable targets (missing body
    data) — the banner then shows the generic line instead of numbers.
    """
    today = date.today()
    profile = get_fuel_profile(member)
    targets = fuel_targets(member, day_type_for(member, today),
                           profile.goal_direction)
    if not targets:
        return None
    totals = day_totals(member, today)['totals']
    protein = totals['protein']
    protein_target = targets['protein']
    return {
        'protein': protein,
        'protein_target': protein_target,
        'protein_pct': min(100, round(protein / protein_target * 100))
                       if protein_target else 0,
        'calories': totals['calories'],
        'calories_target': targets['calories'],
    }


def get_fuel_profile(member):
    """FuelProfile for the member, created on first use (goal unset)."""
    from .models import FuelProfile
    profile, _ = FuelProfile.objects.get_or_create(member=member)
    return profile


# ---------------------------------------------------------------------------
# Day totals — Fuel meals + legacy NutritionLog (Alex chat) entries.
# ---------------------------------------------------------------------------

def day_totals(member, day):
    """Totals for one date, merging FuelMeal rows and NutritionLog rows."""
    from .models import FuelMeal, NutritionLog
    meals = list(FuelMeal.objects.filter(member=member, date=day).order_by('created_at'))
    alex_logs = list(NutritionLog.objects.filter(member=member, logged_date=day).order_by('created_at'))
    totals = {
        'calories': sum(m.calories for m in meals) + sum(l.total_calories for l in alex_logs),
        'protein': sum(m.protein_g for m in meals) + sum(l.total_protein_g for l in alex_logs),
        'carbs': sum(m.carbs_g for m in meals) + sum(l.total_carbs_g for l in alex_logs),
        'fat': sum(m.fat_g for m in meals) + sum(l.total_fat_g for l in alex_logs),
    }
    by_type = {'breakfast': [], 'lunch': [], 'dinner': [], 'snack': []}
    for m in meals:
        by_type.setdefault(m.meal_type, []).append(m)
    return {'totals': totals, 'meals': meals, 'by_type': by_type, 'alex_logs': alex_logs}


def day_type_for(member, day):
    """Day type for a date ('rest' when never set)."""
    from .models import FuelDay
    row = FuelDay.objects.filter(member=member, date=day).first()
    return row.day_type if row else 'rest'


# ---------------------------------------------------------------------------
# Cheat meal — one per week (Monday-Sunday).
# ---------------------------------------------------------------------------

def week_bounds(day):
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=6)


def cheat_status(member, day):
    """{'used': bool, 'dish': str|None, 'week_start': date, 'week_end': date}."""
    from .models import FuelMeal
    monday, sunday = week_bounds(day)
    cheat = (FuelMeal.objects
             .filter(member=member, date__gte=monday, date__lte=sunday, is_cheat=True)
             .order_by('date', 'created_at').first())
    return {'used': cheat is not None,
            'dish': cheat.food_name if cheat else None,
            'week_start': monday, 'week_end': sunday}


# ---------------------------------------------------------------------------
# Week view — Mon-Sun balance + Sunday cheat-meal unlock.
#
# A Mon-Sat day counts as "on plan" when meals were logged and protein
# reached at least 90% of the day's target (the same bar the coach note
# uses for "great work"; without body data, a logged day counts).
# CHEAT_UNLOCK_DAYS on-plan days unlock the Sunday cheat meal. The unlock
# is a reward display only — cheat-meal logging itself is unchanged
# (still one per week, any day, via the existing checkbox). The week is
# the unit that counts, never one day: no guilt framing anywhere.
# ---------------------------------------------------------------------------

CHEAT_UNLOCK_DAYS = 4
ON_PLAN_PROTEIN_PCT = 0.9


def week_summary(member, today=None):
    """Mon-Sun week balance and cheat-meal unlock progress for the Fuel page."""
    today = today or date.today()
    monday, sunday = week_bounds(today)
    profile = get_fuel_profile(member)
    days = []
    on_plan_days = 0
    week_calories = week_calorie_target = 0
    week_protein = week_protein_target = 0
    for i in range(7):
        day = monday + timedelta(days=i)
        day_type = day_type_for(member, day)
        targets = fuel_targets(member, day_type, profile.goal_direction)
        totals = day_totals(member, day)['totals']
        logged = totals['calories'] > 0 or totals['protein'] > 0
        protein_target = targets['protein'] if targets else None
        on_plan = bool(
            i < 6 and day <= today and logged
            and (not protein_target
                 or totals['protein'] >= protein_target * ON_PLAN_PROTEIN_PCT))
        if on_plan:
            on_plan_days += 1
        if day <= today and targets:
            week_calories += totals['calories']
            week_calorie_target += targets['calories']
            week_protein += totals['protein']
            week_protein_target += targets['protein']
        days.append({
            'date': day,
            'label': day.strftime('%a'),
            'day_type': day_type,
            'calories': totals['calories'],
            'protein': totals['protein'],
            'calorie_target': targets['calories'] if targets else None,
            'protein_target': protein_target,
            'logged': logged,
            'on_plan': on_plan,
            'is_today': day == today,
            'is_future': day > today,
            'is_sunday': i == 6,
        })
    cheat = cheat_status(member, today)
    return {
        'days': days,
        'week_start': monday,
        'week_end': sunday,
        'on_plan_days': on_plan_days,
        'unlock_threshold': CHEAT_UNLOCK_DAYS,
        'unlock_dots': [n < on_plan_days for n in range(CHEAT_UNLOCK_DAYS)],
        'unlocked': on_plan_days >= CHEAT_UNLOCK_DAYS,
        'is_sunday': today == sunday,
        'cheat_used': cheat['used'],
        'cheat_dish': cheat['dish'],
        'calories': week_calories,
        'calorie_target': week_calorie_target,
        'protein': week_protein,
        'protein_target': week_protein_target,
        # Positive = under the week's calorie target so far.
        'balance': week_calorie_target - week_calories,
    }


# ---------------------------------------------------------------------------
# Points + streak. Points are computed, never stored:
#   +10 per logged meal, +10 per weigh-in day,
#   +20 bonus per fully logged day (breakfast + lunch + dinner present).
# Streak = consecutive days ending today (or yesterday) with >= 1 meal.
# ---------------------------------------------------------------------------

def points_and_streak(member, today=None):
    from .models import FuelDay, FuelMeal, FuelWeight
    today = today or date.today()
    meal_count = FuelMeal.objects.filter(member=member).count()
    weighin_days = FuelWeight.objects.filter(member=member).values('date').distinct().count()
    full_days = 0
    for d in FuelDay.objects.filter(member=member).values_list('date', flat=True).distinct():
        types = set(FuelMeal.objects.filter(member=member, date=d)
                    .values_list('meal_type', flat=True))
        if {'breakfast', 'lunch', 'dinner'} <= types:
            full_days += 1
    points = meal_count * 10 + weighin_days * 10 + full_days * 20
    streak = 0
    cursor = today
    logged_dates = set(FuelMeal.objects.filter(member=member)
                       .values_list('date', flat=True))
    if cursor not in logged_dates:
        cursor = today - timedelta(days=1)
    while cursor in logged_dates:
        streak += 1
        cursor -= timedelta(days=1)
    return {'points': points, 'streak': streak, 'full_days': full_days,
            'meals_logged': meal_count, 'weighin_days': weighin_days}


# ---------------------------------------------------------------------------
# Kg milestones — one card per whole-kg level crossed toward the goal.
# Loss: floor(weight) drops to a new integer (62.4 -> 61.6 crosses into 61).
# Gain: ceil(weight) rises to a new integer. Each level is created once.
# ---------------------------------------------------------------------------

def check_milestones(member, prev_weight, new_weight):
    """Create FuelMilestone rows for levels crossed between two weigh-ins."""
    from .models import FuelMilestone
    if prev_weight is None or new_weight is None:
        return []
    profile = get_fuel_profile(member)
    goal = float(profile.goal_weight_kg) if profile.goal_weight_kg else None
    created = []
    if profile.goal_direction == 'gain':
        import math
        prev_level, new_level = math.ceil(float(prev_weight)), math.ceil(float(new_weight))
        if new_level > prev_level:
            for level in range(prev_level + 1, new_level + 1):
                if goal is not None and level > goal:
                    continue
                obj, was_created = FuelMilestone.objects.get_or_create(
                    member=member, kg_level=level)
                if was_created:
                    created.append(obj)
    else:
        import math
        prev_level, new_level = math.floor(float(prev_weight)), math.floor(float(new_weight))
        if new_level < prev_level:
            for level in range(prev_level - 1, new_level - 1, -1):
                if goal is not None and level < goal:
                    continue
                obj, was_created = FuelMilestone.objects.get_or_create(
                    member=member, kg_level=level)
                if was_created:
                    created.append(obj)
    return created


def milestone_text(member, milestone):
    """Celebration line for a milestone level, e.g. 'Amazing! Only 3 kg to go!'"""
    profile = get_fuel_profile(member)
    goal = float(profile.goal_weight_kg) if profile.goal_weight_kg else None
    if goal is None:
        return 'Amazing! You crossed %s kg!' % milestone.kg_level
    remaining = abs(goal - milestone.kg_level)
    if remaining == 0:
        return 'Amazing! You reached your goal!'
    return 'Amazing! Only %s kg to go!' % (('%g' % remaining),)


# ---------------------------------------------------------------------------
# Weekly coach note — plain words, hedged estimates, praise first.
# ---------------------------------------------------------------------------

def weekly_coach_note(member, today=None):
    """Coach note for the current Mon-Sun week, or None when too little data."""
    from .models import FuelDay, FuelMeal, FuelWeight
    today = today or date.today()
    monday, sunday = week_bounds(today)
    weights = list(FuelWeight.objects.filter(
        member=member, date__gte=monday, date__lte=sunday).order_by('date'))
    profile = get_fuel_profile(member)
    targets = fuel_targets(member, 'rest', profile.goal_direction)
    if targets is None:
        return None
    # Average protein / calories over days with meals in the last 7 days.
    days_with_meals, protein_sum, kcal_sum, target_sum = 0, 0.0, 0.0, 0.0
    for i in range(7):
        d = today - timedelta(days=i)
        totals = day_totals(member, d)['totals']
        if totals['calories'] > 0 or totals['protein'] > 0:
            days_with_meals += 1
            protein_sum += totals['protein']
            kcal_sum += totals['calories']
            t = fuel_targets(member, day_type_for(member, d), profile.goal_direction)
            target_sum += (t['calories'] if t else targets['calories'])
    training_days = FuelDay.objects.filter(
        member=member, date__gte=monday, date__lte=sunday,
        day_type__in=('gym', 'soccer')).count()
    if days_with_meals == 0 and len(weights) < 2:
        return None
    avg_protein = protein_sum / days_with_meals if days_with_meals else 0
    avg_kcal = kcal_sum / days_with_meals if days_with_meals else 0
    avg_target = target_sum / days_with_meals if days_with_meals else targets['calories']
    lines = []
    lines.append('Great job logging this week — every meal you log makes the '
                 'picture clearer, and that alone is already a win.')
    lines.append('Protein averaged %s g a day (goal %s g)%s.'
                 % ('%g' % round(avg_protein),
                    targets['protein'],
                    ' — great work' if avg_protein >= targets['protein'] * 0.9 else ''))
    weight_change = None
    if len(weights) >= 2:
        weight_change = float(weights[-1].weight_kg) - float(weights[0].weight_kg)
        if weight_change <= -0.3:
            lines.append('You are down roughly %s kg this week — steady progress.'
                         % ('%g' % round(abs(weight_change), 1)))
        elif weight_change >= 0.3:
            lines.append('Your weight is up roughly %s kg this week.'
                         % ('%g' % round(weight_change, 1)))
        else:
            lines.append('Your weight stayed roughly the same this week.')
    if weight_change is not None and weight_change <= -1.0:
        lines.append('That is a fast drop — make sure you are eating enough to '
                     'train well. If it keeps dropping this fast, tell your coach.')
    stalled = weight_change is not None and weight_change >= -0.3
    if stalled and avg_protein >= targets['protein'] * 0.9 and training_days >= 2:
        lines.append('Since your protein stayed high and you trained %s days, '
                     'this is likely muscle, not fat — roughly 0.1–0.3 kg of it '
                     'could be muscle. That is an estimate, not a measurement: '
                     'only a smart scale or body measurements can confirm it.'
                     % training_days)
    elif stalled and avg_kcal > avg_target and training_days < 2:
        lines.append('A gentle place to add a deficit is slightly smaller portions '
                     'at dinner or an extra walk — no crash diets, just a small step.')
    return ' '.join(lines)


def match_food_item(name):
    """Best FoodItem match for a recognised dish name, or None.

    Matches against the base name (part before the first comma, e.g.
    'Chicken breast' from 'Chicken breast, cooked'): exact, then
    startswith, then substring. Deterministic — first match in name order.
    """
    from .models import FoodItem
    query = ' '.join((name or '').lower().split())
    if not query:
        return None
    items = list(FoodItem.objects.all().order_by('name'))

    def _base(food_name):
        return ' '.join(food_name.lower().split(',')[0].split())

    for item in items:
        if _base(item.name) == query:
            return item
    for item in items:
        if _base(item.name).startswith(query) or query.startswith(_base(item.name)):
            return item
    for item in items:
        if _base(item.name) in query or query in _base(item.name):
            return item
    return None


# ---------------------------------------------------------------------------
# Barcode — Open Food Facts (free, no key). Nutri-Score verdicts in plain words.
# ---------------------------------------------------------------------------

OFF_URL = 'https://world.openfoodfacts.org/api/v0/product/{code}.json'

NUTRISCORE_VERDICTS = {
    'A': 'Excellent choice — a great everyday food.',
    'B': 'Good choice — fine for every day.',
    'C': 'Okay in moderation — fine sometimes, not the base of every meal.',
    'D': 'More of a treat — better not every day.',
    'E': 'Best as an occasional treat.',
}


def nutriscore_verdict(grade):
    return NUTRISCORE_VERDICTS.get((grade or '').upper(),
                                    'No Nutri-Score for this product.')


def lookup_barcode(code):
    """Look a barcode up on Open Food Facts. Returns dict with found=True/False."""
    code = (code or '').strip()
    if not code.isdigit():
        return {'found': False, 'error': 'Enter the digits from the barcode.'}
    req = urllib.request.Request(
        OFF_URL.format(code=code),
        headers={'User-Agent': 'GYMprogrm/1.0 (nutrition lookup)'})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except (urllib.error.URLError, TimeoutError, ValueError):
        return {'found': False,
                'error': 'Could not reach Open Food Facts. Enter the product manually.'}
    if data.get('status') != 1:
        return {'found': False,
                'error': 'Product not found. Enter it manually.'}
    product = data.get('product') or {}
    nutriments = product.get('nutriments') or {}

    def _num(key):
        try:
            return float(nutriments.get(key) or 0)
        except (TypeError, ValueError):
            return 0.0

    grade = (product.get('nutriscore_grade') or '').upper()
    calories = _num('energy-kcal_100g')
    protein = _num('proteins_100g')
    carbs = _num('carbohydrates_100g')
    fat = _num('fat_100g')
    return {
        'found': True,
        'code': code,
        'name': product.get('product_name') or product.get('generic_name') or 'Unknown product',
        'brand': product.get('brands', ''),
        'nutriscore': grade,
        'verdict': nutriscore_verdict(grade),
        'calories_100g': calories,
        'protein_100g': protein,
        'carbs_100g': carbs,
        'fat_100g': fat,
        # Short aliases — the Fuel barcode JS reads these names.
        'calories': calories,
        'protein': protein,
        'carbs': carbs,
        'fat': fat,
    }


# ---------------------------------------------------------------------------
# Food table seed — standard per-100 g values (USDA FoodData Central).
# ---------------------------------------------------------------------------

FOOD_TABLE_SEED = [
    # name, kcal, protein, carbs, fat, category
    ('Chicken breast, cooked', 165, 31.0, 0.0, 3.6, 'Meat'),
    ('Chicken thigh, cooked', 209, 26.0, 0.0, 11.0, 'Meat'),
    ('Turkey breast, cooked', 135, 30.0, 0.0, 1.0, 'Meat'),
    ('Ground beef 90/10, cooked', 217, 26.0, 0.0, 12.0, 'Meat'),
    ('Salmon, cooked', 206, 22.0, 0.0, 12.0, 'Fish'),
    ('Tuna, canned in water', 116, 26.0, 0.0, 1.0, 'Fish'),
    ('Eggs, whole', 155, 13.0, 1.1, 11.0, 'Eggs & dairy'),
    ('Egg whites', 52, 11.0, 0.7, 0.2, 'Eggs & dairy'),
    ('Greek yogurt 2%', 73, 10.0, 3.6, 2.0, 'Eggs & dairy'),
    ('Cottage cheese, low fat', 72, 12.0, 3.0, 1.0, 'Eggs & dairy'),
    ('Milk 2%', 50, 3.4, 4.8, 2.0, 'Eggs & dairy'),
    ('Mozzarella, part skim', 254, 24.0, 3.0, 16.0, 'Eggs & dairy'),
    ('Tofu', 76, 8.0, 1.9, 4.8, 'Plant protein'),
    ('Hummus', 166, 7.9, 14.3, 9.6, 'Plant protein'),
    ('Protein powder (whey, dry)', 400, 80.0, 6.0, 5.0, 'Plant protein'),
    ('Cooked rice (white)', 130, 2.7, 28.0, 0.3, 'Grains'),
    ('Cooked pasta', 158, 5.8, 31.0, 0.9, 'Grains'),
    ('Oats, dry', 389, 16.9, 66.0, 6.9, 'Grains'),
    ('Quinoa, cooked', 120, 4.4, 21.0, 1.9, 'Grains'),
    ('Whole wheat bread', 247, 13.0, 41.0, 3.4, 'Grains'),
    ('White bread', 265, 9.0, 49.0, 3.2, 'Grains'),
    ('Sweet potato, cooked', 90, 2.0, 21.0, 0.1, 'Grains'),
    ('Banana', 89, 1.1, 23.0, 0.3, 'Fruit'),
    ('Apple', 52, 0.3, 14.0, 0.2, 'Fruit'),
    ('Avocado', 160, 2.0, 9.0, 15.0, 'Fruit'),
    ('Broccoli, cooked', 35, 2.4, 7.0, 0.4, 'Vegetables'),
    ('Almonds', 579, 21.0, 22.0, 50.0, 'Nuts & fats'),
    ('Peanut butter', 588, 25.0, 22.0, 50.0, 'Nuts & fats'),
    ('Olive oil', 884, 0.0, 0.0, 100.0, 'Nuts & fats'),
]


# ---------------------------------------------------------------------------
# Voice food entry + recent foods (Dec 2026, Lose It-inspired).
# "one egg", "two bananas", "150 grams chicken breast", "half an avocado".
# The parse only PROPOSES a food; the confirm screen is what logs it.
# ---------------------------------------------------------------------------

import re as _re

_NUMBER_WORDS = {
    'a': 1, 'an': 1, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
    'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'eleven': 11,
    'twelve': 12, 'half': 0.5, 'quarter': 0.25,
}

# Spoken name -> (food-table base name, grams in one typical piece/serving).
_VOICE_ALIASES = {
    'egg': ('Eggs, whole', 50), 'eggs': ('Eggs, whole', 50),
    'egg white': ('Egg whites', 33), 'egg whites': ('Egg whites', 33),
    'banana': ('Banana', 118), 'apple': ('Apple', 182),
    'avocado': ('Avocado', 150),
    'chicken breast': ('Chicken breast, cooked', 150),
    'chicken': ('Chicken breast, cooked', 150),
    'salmon': ('Salmon, cooked', 150), 'tuna': ('Tuna, canned in water', 120),
    'rice': ('Cooked rice (white)', 180), 'pasta': ('Cooked pasta', 180),
    'oats': ('Oats, dry', 40), 'oatmeal': ('Oats, dry', 40),
    'bread': ('Whole wheat bread', 30), 'toast': ('Whole wheat bread', 30),
    'yogurt': ('Greek yogurt 2%', 170), 'greek yogurt': ('Greek yogurt 2%', 170),
    'cottage cheese': ('Cottage cheese, low fat', 150),
    'milk': ('Milk 2%', 240), 'cheese': ('Mozzarella, part skim', 30),
    'tofu': ('Tofu', 120), 'hummus': ('Hummus', 60),
    'protein shake': ('Protein powder (whey, dry)', 30),
    'protein powder': ('Protein powder (whey, dry)', 30),
    'almonds': ('Almonds', 30), 'peanut butter': ('Peanut butter', 32),
    'broccoli': ('Broccoli, cooked', 150),
    'sweet potato': ('Sweet potato, cooked', 150),
    'quinoa': ('Quinoa, cooked', 180),
    'turkey': ('Turkey breast, cooked', 150),
    'beef': ('Ground beef 90/10, cooked', 150),
}

_UNIT_GRAMS = {'g': 1, 'gram': 1, 'grams': 1, 'kg': 1000, 'kilogram': 1000,
               'kilograms': 1000, 'oz': 28.35, 'ounce': 28.35, 'ounces': 28.35,
               'cup': 240, 'cups': 240, 'tablespoon': 15, 'tablespoons': 15,
               'tbsp': 15, 'teaspoon': 5, 'teaspoons': 5, 'tsp': 5}


def parse_voice_food(member, transcript):
    """Parse a spoken food into a confirmable proposal, or None.

    Returns {'name', 'grams', 'calories', 'protein', 'carbs', 'fat',
    'quantity', 'transcript', 'matched'} where matched is 'custom',
    'table' or 'estimate' (unknown food: zero macros, user fills them in).
    """
    text = ' '.join((transcript or '').lower().replace(',', '.').split())
    text = _re.sub(r'^(i (ate|had|drank)|log|add)\s+', '', text).strip(' .')
    if not text:
        return None

    quantity = None
    grams = None
    m = _re.match(r'^(\d+(?:\.\d+)?)\s*(kg|kilograms?|grams?|g|oz|ounces?|'
                  r'cups?|tablespoons?|tbsp|teaspoons?|tsp)\b\s*(?:of\s+)?(.*)$', text)
    if m:
        grams = float(m.group(1)) * _UNIT_GRAMS[m.group(2)]
        text = m.group(3).strip()
    else:
        m = _re.match(r'^(\d+(?:\.\d+)?)\s+(.*)$', text)
        if m:
            quantity = float(m.group(1))
            text = m.group(2).strip()
        else:
            first, _, rest = text.partition(' ')
            if first in _NUMBER_WORDS and rest:
                quantity = _NUMBER_WORDS[first]
                text = rest.strip()
    text = _re.sub(r'^(of|a|an|the)\s+', '', text).strip()

    # 1) The member's own foods win.
    if member is not None:
        from .models import FuelCustomFood
        for food in FuelCustomFood.objects.filter(member=member):
            if food.name.lower() in text or text in food.name.lower():
                qty = quantity or 1
                return {'name': food.name, 'grams': None, 'quantity': qty,
                        'calories': round(food.calories * qty),
                        'protein': round(food.protein_g * qty, 1),
                        'carbs': round(food.carbs_g * qty, 1),
                        'fat': round(food.fat_g * qty, 1),
                        'transcript': transcript, 'matched': 'custom'}

    # 2) Aliases with a typical piece size, then the shared food table.
    alias = _VOICE_ALIASES.get(text)
    if alias is None:  # singular/plural tolerance
        alias = _VOICE_ALIASES.get(text.rstrip('s'))
    item = None
    piece_grams = None
    if alias:
        from .models import FoodItem
        item = FoodItem.objects.filter(name=alias[0]).first()
        piece_grams = alias[1]
    if item is None:
        item = match_food_item(text)
    if item is not None:
        if grams is None:
            grams = (quantity or 1) * (piece_grams or 100)
        macros = item.macros_for(grams)
        return {'name': item.name, 'grams': round(grams),
                'quantity': quantity or 1,
                'calories': macros['calories'], 'protein': macros['protein'],
                'carbs': macros['carbs'], 'fat': macros['fat'],
                'transcript': transcript, 'matched': 'table'}

    # 3) Unknown food: propose the name, macros left for the user.
    return {'name': text.title(), 'grams': round(grams) if grams else None,
            'quantity': quantity or 1, 'calories': 0, 'protein': 0,
            'carbs': 0, 'fat': 0, 'transcript': transcript,
            'matched': 'estimate'}


def recent_foods(member, limit=8):
    """Most recently logged distinct foods, newest first (one-tap re-add)."""
    from .models import FuelMeal
    seen, out = set(), []
    meals = (FuelMeal.objects.filter(member=member)
             .order_by('-created_at')[:200])
    for meal in meals:
        key = meal.food_name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({
            'name': meal.food_name, 'grams': meal.grams,
            'calories': meal.calories, 'protein': meal.protein_g,
            'carbs': meal.carbs_g, 'fat': meal.fat_g,
            'last_date': meal.date,
        })
        if len(out) >= limit:
            break
    return out
