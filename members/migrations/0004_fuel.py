# Generated for the Fuel nutrition tracker. Hand-written (makemigrations was
# not run); verify with: python manage.py makemigrations --check --dry-run
# Expected result: "No changes detected".
import django.db.models.deletion
from django.db import migrations, models


# Food table seed — frozen copy of members/fuel.py FOOD_TABLE_SEED
# (name, kcal, protein, carbs, fat, category) per 100 g.
FOOD_TABLE_SEED = [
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


def seed_food_table(apps, schema_editor):
    FoodItem = apps.get_model('members', 'FoodItem')
    for name, kcal, protein, carbs, fat, category in FOOD_TABLE_SEED:
        FoodItem.objects.get_or_create(
            name=name,
            defaults={'calories_100g': kcal, 'protein_100g': protein,
                      'carbs_100g': carbs, 'fat_100g': fat,
                      'category': category, 'is_common': True})


def unseed_food_table(apps, schema_editor):
    FoodItem = apps.get_model('members', 'FoodItem')
    names = [row[0] for row in FOOD_TABLE_SEED]
    FoodItem.objects.filter(name__in=names).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('members', '0003_independentmember_plan_and_more'),
    ]

    operations = [
        migrations.CreateModel(
            name='FuelProfile',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('goal_weight_kg', models.DecimalField(blank=True, decimal_places=1, max_digits=5, null=True)),
                ('goal_direction', models.CharField(choices=[('loss', 'Lose weight'), ('gain', 'Gain weight')], default='loss', max_length=10)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('member', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='fuel_profile', to='members.independentmember')),
            ],
        ),
        migrations.CreateModel(
            name='FoodItem',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=200, unique=True)),
                ('calories_100g', models.FloatField()),
                ('protein_100g', models.FloatField()),
                ('carbs_100g', models.FloatField()),
                ('fat_100g', models.FloatField()),
                ('category', models.CharField(blank=True, max_length=100)),
                ('is_common', models.BooleanField(default=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={
                'ordering': ['name'],
            },
        ),
        migrations.CreateModel(
            name='FuelDay',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.DateField()),
                ('day_type', models.CharField(choices=[('rest', 'Rest day'), ('gym', 'Gym day'), ('soccer', 'Soccer day')], default='rest', max_length=10)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('member', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='fuel_days', to='members.independentmember')),
            ],
            options={
                'ordering': ['-date'],
                'constraints': [models.UniqueConstraint(fields=('member', 'date'), name='unique_fuel_day')],
            },
        ),
        migrations.CreateModel(
            name='FuelMeal',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.DateField()),
                ('meal_type', models.CharField(choices=[('breakfast', 'Breakfast'), ('lunch', 'Lunch'), ('dinner', 'Dinner'), ('snack', 'Snack')], max_length=10)),
                ('food_name', models.CharField(max_length=200)),
                ('grams', models.FloatField(blank=True, null=True)),
                ('calories', models.FloatField(default=0)),
                ('protein_g', models.FloatField(default=0)),
                ('carbs_g', models.FloatField(default=0)),
                ('fat_g', models.FloatField(default=0)),
                ('is_cheat', models.BooleanField(default=False)),
                ('is_shake', models.BooleanField(default=False)),
                ('barcode', models.CharField(blank=True, max_length=30)),
                ('photo', models.ImageField(blank=True, null=True, upload_to='fuel_meals/')),
                ('source', models.CharField(choices=[('food_table', 'Food table'), ('manual', 'Manual entry'), ('barcode', 'Barcode scan')], default='manual', max_length=12)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('food_item', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='members.fooditem')),
                ('member', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='fuel_meals', to='members.independentmember')),
            ],
            options={
                'ordering': ['date', 'created_at'],
            },
        ),
        migrations.CreateModel(
            name='FuelWeight',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.DateField()),
                ('weight_kg', models.DecimalField(decimal_places=1, max_digits=5)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('member', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='fuel_weights', to='members.independentmember')),
            ],
            options={
                'ordering': ['-date'],
                'constraints': [models.UniqueConstraint(fields=('member', 'date'), name='unique_fuel_weight')],
            },
        ),
        migrations.CreateModel(
            name='FuelMilestone',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kg_level', models.IntegerField()),
                ('dismissed', models.BooleanField(default=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('member', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='fuel_milestones', to='members.independentmember')),
            ],
            options={
                'ordering': ['-created_at'],
                'constraints': [models.UniqueConstraint(fields=('member', 'kg_level'), name='unique_fuel_milestone')],
            },
        ),
        migrations.RunPython(seed_food_table, unseed_food_table),
    ]
