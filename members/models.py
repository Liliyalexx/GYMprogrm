from django.db import models
from django.contrib.auth.models import User


class IndependentMember(models.Model):
    PLAN_FREE = 'free'
    PLAN_PRO = 'pro'
    PLAN_CHOICES = [(PLAN_FREE, 'Free'), (PLAN_PRO, 'Pro')]

    GENDER_CHOICES = [('M', 'Male'), ('F', 'Female'), ('O', 'Other')]
    ACTIVITY_CHOICES = [
        ('sedentary', 'Sedentary'),
        ('light', 'Light (1–2 days/week)'),
        ('moderate', 'Moderate (3–4 days/week)'),
        ('active', 'Active (5+ days/week)'),
        ('very_active', 'Very Active / Athlete'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='member')
    name = models.CharField(max_length=200)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=1, choices=GENDER_CHOICES, blank=True)
    height_cm = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    weight_kg = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    photo = models.ImageField(upload_to='member_photos/', null=True, blank=True)
    goals = models.TextField(blank=True)
    health_conditions = models.TextField(blank=True)
    activity_level = models.CharField(max_length=20, choices=ACTIVITY_CHOICES, blank=True)
    doctor_prescription_file = models.FileField(upload_to='member_prescriptions/', null=True, blank=True)
    blood_test_file = models.FileField(upload_to='member_blood_tests/', null=True, blank=True)
    blood_analysis = models.JSONField(null=True, blank=True)
    photo_analysis = models.TextField(blank=True)
    onboarding_complete = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    # Billing
    plan = models.CharField(max_length=10, choices=PLAN_CHOICES, default=PLAN_FREE)
    stripe_customer_id = models.CharField(max_length=100, blank=True)
    stripe_subscription_id = models.CharField(max_length=100, blank=True)
    subscription_status = models.CharField(max_length=30, blank=True)
    subscription_current_period_end = models.DateTimeField(null=True, blank=True)

    @property
    def is_pro(self):
        return self.plan == self.PLAN_PRO

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name

    @property
    def age(self):
        if not self.date_of_birth:
            return None
        from datetime import date
        today = date.today()
        return today.year - self.date_of_birth.year - (
            (today.month, today.day) < (self.date_of_birth.month, self.date_of_birth.day)
        )


class MemberProgram(models.Model):
    member = models.ForeignKey(IndependentMember, on_delete=models.CASCADE, related_name='programs')
    name = models.CharField(max_length=200)
    ai_reasoning = models.TextField(blank=True)
    training_days_per_week = models.PositiveSmallIntegerField(default=3)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.name} — {self.member.name}'


class MemberProgramDay(models.Model):
    program = models.ForeignKey(MemberProgram, on_delete=models.CASCADE, related_name='days')
    day_number = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['day_number']

    def __str__(self):
        return f'Day {self.day_number}: {self.name}'


class MemberExercise(models.Model):
    day = models.ForeignKey(MemberProgramDay, on_delete=models.CASCADE, related_name='exercises')
    exercise = models.ForeignKey('programs.ExerciseLibrary', on_delete=models.CASCADE)
    sets = models.CharField(max_length=50, blank=True)
    reps = models.CharField(max_length=50, blank=True)
    notes = models.CharField(max_length=500, blank=True)
    order = models.PositiveSmallIntegerField(default=0)
    completed = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['order']

    def __str__(self):
        return self.exercise.name


class CoachConversation(models.Model):
    member = models.ForeignKey(IndependentMember, on_delete=models.CASCADE, related_name='conversations')
    title = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return f'{self.member.name} — {self.title or "New chat"}'


class CoachMessage(models.Model):
    ROLE_CHOICES = [('user', 'User'), ('assistant', 'Assistant')]
    conversation = models.ForeignKey(CoachConversation, on_delete=models.CASCADE, related_name='messages')
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']


class NutritionLog(models.Model):
    member = models.ForeignKey(IndependentMember, on_delete=models.CASCADE, related_name='nutrition_logs')
    logged_date = models.DateField()
    raw_input = models.TextField()
    items = models.JSONField(default=list)
    total_calories = models.FloatField(default=0)
    total_protein_g = models.FloatField(default=0)
    total_carbs_g = models.FloatField(default=0)
    total_fat_g = models.FloatField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-logged_date', '-created_at']


class PostureAnalysis(models.Model):
    member = models.ForeignKey(IndependentMember, on_delete=models.CASCADE, related_name='posture_analyses')
    photo = models.ImageField(upload_to='member_posture/')
    ai_analysis = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'Posture — {self.member.name} — {self.created_at.date()}'


class TrainerBilling(models.Model):
    PLAN_FREE = 'free'
    PLAN_GROWING = 'growing'
    PLAN_UNLIMITED = 'unlimited'
    PLAN_CHOICES = [
        (PLAN_FREE, 'Free (up to 3 clients)'),
        (PLAN_GROWING, 'Growing ($20/mo)'),
        (PLAN_UNLIMITED, 'Unlimited ($50/mo)'),
    ]
    CLIENT_LIMITS = {PLAN_FREE: 3, PLAN_GROWING: 20, PLAN_UNLIMITED: 999999}

    user = models.OneToOneField('auth.User', on_delete=models.CASCADE, related_name='trainer_billing')
    plan = models.CharField(max_length=20, choices=PLAN_CHOICES, default=PLAN_FREE)
    stripe_customer_id = models.CharField(max_length=100, blank=True)
    stripe_subscription_id = models.CharField(max_length=100, blank=True)
    subscription_status = models.CharField(max_length=30, blank=True)
    subscription_current_period_end = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'TrainerBilling — {self.user.username} — {self.plan}'

    @property
    def client_limit(self):
        return self.CLIENT_LIMITS.get(self.plan, 3)


class ExerciseDemo(models.Model):
    """DALL-E generated demonstration images for an exercise."""
    exercise = models.OneToOneField(
        'programs.ExerciseLibrary', on_delete=models.CASCADE, related_name='demo'
    )
    image_start = models.ImageField(upload_to='exercise_demos/', null=True, blank=True)
    image_mid = models.ImageField(upload_to='exercise_demos/', null=True, blank=True)
    prompt_used = models.TextField(blank=True)
    generated_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'Demo — {self.exercise.name}'
# ---------------------------------------------------------------------------
# Fuel nutrition tracker — APPEND these models to members/models.py
# (after the NutritionLog model). Register them in members/admin.py and add
# the 0004_fuel migration (see migrations/0004_fuel.py in this package).
# ---------------------------------------------------------------------------

class FuelProfile(models.Model):
    """Fuel nutrition settings for a member (goal weight + direction).

    Targets themselves are computed on the fly from the member's current
    weight/height/age (see members/fuel.py), so a weight change updates
    every target automatically.
    """
    GOAL_LOSS = 'loss'
    GOAL_GAIN = 'gain'
    GOAL_CHOICES = [(GOAL_LOSS, 'Lose weight'), (GOAL_GAIN, 'Gain weight')]

    member = models.OneToOneField(
        IndependentMember, on_delete=models.CASCADE, related_name='fuel_profile')
    goal_weight_kg = models.DecimalField(
        max_digits=5, decimal_places=1, null=True, blank=True)
    goal_direction = models.CharField(
        max_length=10, choices=GOAL_CHOICES, default=GOAL_LOSS)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'Fuel — {self.member.name} → {self.goal_weight_kg} kg'


class FoodItem(models.Model):
    """Shared food table: macros per 100 g, used by the Fuel add-meal form."""
    name = models.CharField(max_length=200, unique=True)
    calories_100g = models.FloatField()
    protein_100g = models.FloatField()
    carbs_100g = models.FloatField()
    fat_100g = models.FloatField()
    category = models.CharField(max_length=100, blank=True)
    is_common = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    def macros_for(self, grams):
        """Macros for a portion in grams, scaled from the per-100 g values."""
        factor = grams / 100.0
        return {
            'calories': round(self.calories_100g * factor),
            'protein': round(self.protein_100g * factor, 1),
            'carbs': round(self.carbs_100g * factor, 1),
            'fat': round(self.fat_100g * factor, 1),
        }


class FuelDay(models.Model):
    """Day type (rest / gym / soccer) chosen for one calendar day."""
    DAY_REST = 'rest'
    DAY_GYM = 'gym'
    DAY_SOCCER = 'soccer'
    DAY_CHOICES = [
        (DAY_REST, 'Rest day'),
        (DAY_GYM, 'Gym day'),
        (DAY_SOCCER, 'Soccer day'),
    ]

    member = models.ForeignKey(
        IndependentMember, on_delete=models.CASCADE, related_name='fuel_days')
    date = models.DateField()
    day_type = models.CharField(max_length=10, choices=DAY_CHOICES, default=DAY_REST)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date']
        constraints = [
            models.UniqueConstraint(fields=['member', 'date'], name='unique_fuel_day'),
        ]

    def __str__(self):
        return f'{self.member.name} — {self.date} ({self.day_type})'


class FuelMeal(models.Model):
    """One logged dish inside a meal slot (Breakfast / Lunch / Dinner / Snack)."""
    MEAL_BREAKFAST = 'breakfast'
    MEAL_LUNCH = 'lunch'
    MEAL_DINNER = 'dinner'
    MEAL_SNACK = 'snack'
    MEAL_CHOICES = [
        (MEAL_BREAKFAST, 'Breakfast'),
        (MEAL_LUNCH, 'Lunch'),
        (MEAL_DINNER, 'Dinner'),
        (MEAL_SNACK, 'Snack'),
    ]
    SOURCE_CHOICES = [
        ('food_table', 'Food table'),
        ('manual', 'Manual entry'),
        ('barcode', 'Barcode scan'),
        ('photo_ai', 'Photo (AI)'),
        ('voice', 'Voice entry'),
        ('custom', 'My food'),
        ('recipe', 'Recipe'),
        ('quick', 'Quick calories'),
        ('recent', 'Recent food'),
    ]

    member = models.ForeignKey(
        IndependentMember, on_delete=models.CASCADE, related_name='fuel_meals')
    date = models.DateField()
    meal_type = models.CharField(max_length=10, choices=MEAL_CHOICES)
    food_name = models.CharField(max_length=200)
    food_item = models.ForeignKey(
        FoodItem, on_delete=models.SET_NULL, null=True, blank=True)
    grams = models.FloatField(null=True, blank=True)
    calories = models.FloatField(default=0)
    protein_g = models.FloatField(default=0)
    carbs_g = models.FloatField(default=0)
    fat_g = models.FloatField(default=0)
    is_cheat = models.BooleanField(default=False)
    is_shake = models.BooleanField(default=False)
    barcode = models.CharField(max_length=30, blank=True)
    photo = models.ImageField(upload_to='fuel_meals/', null=True, blank=True)
    source = models.CharField(max_length=12, choices=SOURCE_CHOICES, default='manual')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['date', 'created_at']

    def __str__(self):
        return f'{self.food_name} — {self.member.name} — {self.date}'

    def save(self, *args, **kwargs):
        # A shake is detected by name ("protein shake", "shake") so the
        # end-of-day tip never suggests a second one.
        if not self.is_shake and 'shake' in (self.food_name or '').lower():
            self.is_shake = True
        super().save(*args, **kwargs)


class FuelWeight(models.Model):
    """Daily weight log (kg). Latest entry per day wins; also syncs
    IndependentMember.weight_kg so targets recalculate everywhere."""
    member = models.ForeignKey(
        IndependentMember, on_delete=models.CASCADE, related_name='fuel_weights')
    date = models.DateField()
    weight_kg = models.DecimalField(max_digits=5, decimal_places=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date']
        constraints = [
            models.UniqueConstraint(fields=['member', 'date'], name='unique_fuel_weight'),
        ]

    def __str__(self):
        return f'{self.member.name} — {self.date}: {self.weight_kg} kg'


class FuelMilestone(models.Model):
    """One kg-milestone celebration card (shown once, dismissible)."""
    member = models.ForeignKey(
        IndependentMember, on_delete=models.CASCADE, related_name='fuel_milestones')
    kg_level = models.IntegerField()  # whole-kg level crossed, e.g. 61
    dismissed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['member', 'kg_level'], name='unique_fuel_milestone'),
        ]

    def __str__(self):
        return f'{self.member.name} — {self.kg_level} kg'


# ---------------------------------------------------------------------------
# Fuel extras (Dec 2026, Lose It-inspired): my foods, recipes, Oura.
# ---------------------------------------------------------------------------

class FuelCustomFood(models.Model):
    """A member's own food ("Create New Food"): macros for one serving."""
    member = models.ForeignKey(
        IndependentMember, on_delete=models.CASCADE, related_name='fuel_custom_foods')
    name = models.CharField(max_length=200)
    serving_label = models.CharField(max_length=60, blank=True, default='1 serving')
    calories = models.FloatField(default=0)
    protein_g = models.FloatField(default=0)
    carbs_g = models.FloatField(default=0)
    fat_g = models.FloatField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['member', 'name'],
                                    name='unique_fuel_custom_food'),
        ]

    def __str__(self):
        return f'{self.name} — {self.member.name}'


class FuelRecipe(models.Model):
    """A member's recipe: ingredients with macros, logged per serving."""
    member = models.ForeignKey(
        IndependentMember, on_delete=models.CASCADE, related_name='fuel_recipes')
    name = models.CharField(max_length=200)
    servings = models.FloatField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return f'{self.name} — {self.member.name}'

    def totals(self):
        items = list(self.ingredients.all())
        return {
            'calories': sum(i.calories for i in items),
            'protein': sum(i.protein_g for i in items),
            'carbs': sum(i.carbs_g for i in items),
            'fat': sum(i.fat_g for i in items),
        }

    def per_serving(self):
        servings = self.servings or 1
        return {k: round(v / servings, 1) for k, v in self.totals().items()}


class FuelRecipeIngredient(models.Model):
    recipe = models.ForeignKey(
        FuelRecipe, on_delete=models.CASCADE, related_name='ingredients')
    name = models.CharField(max_length=200)
    grams = models.FloatField(null=True, blank=True)
    calories = models.FloatField(default=0)
    protein_g = models.FloatField(default=0)
    carbs_g = models.FloatField(default=0)
    fat_g = models.FloatField(default=0)

    def __str__(self):
        return f'{self.name} in {self.recipe.name}'


class OuraConnection(models.Model):
    """One member's Oura OAuth2 connection. Tokens live server-side only:
    never rendered into templates, never logged."""
    member = models.OneToOneField(
        IndependentMember, on_delete=models.CASCADE, related_name='oura_connection')
    access_token = models.TextField()
    refresh_token = models.TextField(blank=True)
    scope = models.CharField(max_length=300, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    connected_at = models.DateTimeField(auto_now_add=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f'Oura — {self.member.name}'


class OuraDay(models.Model):
    """Cached Oura daily summary shown in Fuel (steps/sleep/readiness)."""
    member = models.ForeignKey(
        IndependentMember, on_delete=models.CASCADE, related_name='oura_days')
    date = models.DateField()
    steps = models.IntegerField(null=True, blank=True)
    sleep_minutes = models.IntegerField(null=True, blank=True)
    sleep_score = models.IntegerField(null=True, blank=True)
    readiness_score = models.IntegerField(null=True, blank=True)
    workouts = models.JSONField(default=list)  # [{activity, minutes, calories}]
    synced_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date']
        constraints = [
            models.UniqueConstraint(fields=['member', 'date'],
                                    name='unique_oura_day'),
        ]

    def __str__(self):
        return f'Oura {self.member.name} — {self.date}'
