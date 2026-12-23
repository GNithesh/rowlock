from django.contrib import admin

from .models import Event, Section


class SectionInline(admin.TabularInline):
    model = Section
    extra = 0
    # Changing the grid here would not create or remove seats.
    readonly_fields = ["rows", "seats_per_row"]
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ["title", "category", "city", "starts_at", "organiser"]
    list_filter = ["category", "city"]
    search_fields = ["title", "venue"]
    raw_id_fields = ["organiser", "door_staff"]
    inlines = [SectionInline]
