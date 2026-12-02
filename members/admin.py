from django.contrib import admin
from .models import (
    IndependentMember, MemberProgram, MemberProgramDay, MemberExercise,
    CoachConversation, CoachMessage, NutritionLog, PostureAnalysis,
    FuelProfile, FoodItem, FuelDay, FuelMeal, FuelWeight, FuelMilestone,
)


@admin.register(IndependentMember)
class IndependentMemberAdmin(admin.ModelAdmin):
    list_display = ('name', 'email', 'activity_level', 'onboarding_complete', 'created_at')
    list_filter = ('activity_level', 'onboarding_complete', 'gender')
    search_fields = ('name', 'email')
    readonly_fields = ('created_at',)


class MemberExerciseInline(admin.TabularInline):
    model = MemberExercise
    extra = 0
    fields = ('exercise', 'sets', 'reps', 'notes', 'completed', 'order')


class MemberProgramDayInline(admin.TabularInline):
    model = MemberProgramDay
    extra = 0


@admin.register(MemberProgram)
class MemberProgramAdmin(admin.ModelAdmin):
    list_display = ('name', 'member', 'is_active', 'created_at')
    list_filter = ('is_active',)
    inlines = [MemberProgramDayInline]


@admin.register(NutritionLog)
class NutritionLogAdmin(admin.ModelAdmin):
    list_display = ('member', 'logged_date', 'total_calories', 'total_protein_g', 'created_at')
    list_filter = ('logged_date',)


@admin.register(PostureAnalysis)
class PostureAnalysisAdmin(admin.ModelAdmin):
    list_display = ('member', 'created_at')
    readonly_fields = ('ai_analysis',)


admin.site.register(CoachConversation)
admin.site.register(CoachMessage)
# ---------------------------------------------------------------------------
# Fuel admin — APPEND to members/admin.py
# (extend the import list with the Fuel models first)
# ---------------------------------------------------------------------------

# Add to the import list in members/admin.py:
#   from .models import (
#       IndependentMember, MemberProgram, MemberProgramDay, MemberExercise,
#       CoachConversation, CoachMessage, NutritionLog, PostureAnalysis,
#       FuelProfile, FoodItem, FuelDay, FuelMeal, FuelWeight, FuelMilestone,
#   )

@admin.register(FuelProfile)
class FuelProfileAdmin(admin.ModelAdmin):
    list_display = ('member', 'goal_weight_kg', 'goal_direction', 'updated_at')
    list_filter = ('goal_direction',)


@admin.register(FoodItem)
class FoodItemAdmin(admin.ModelAdmin):
    list_display = ('name', 'category', 'calories_100g', 'protein_100g', 'carbs_100g', 'fat_100g')
    list_filter = ('category', 'is_common')
    search_fields = ('name',)


@admin.register(FuelDay)
class FuelDayAdmin(admin.ModelAdmin):
    list_display = ('member', 'date', 'day_type')
    list_filter = ('day_type', 'date')


@admin.register(FuelMeal)
class FuelMealAdmin(admin.ModelAdmin):
    list_display = ('member', 'date', 'meal_type', 'food_name', 'calories', 'protein_g', 'is_cheat')
    list_filter = ('meal_type', 'is_cheat', 'source', 'date')
    search_fields = ('food_name',)


@admin.register(FuelWeight)
class FuelWeightAdmin(admin.ModelAdmin):
    list_display = ('member', 'date', 'weight_kg')
    list_filter = ('date',)


@admin.register(FuelMilestone)
class FuelMilestoneAdmin(admin.ModelAdmin):
    list_display = ('member', 'kg_level', 'dismissed', 'created_at')
    list_filter = ('dismissed',)
