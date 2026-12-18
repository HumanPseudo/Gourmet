from django.contrib import admin

from .models import Employee, Shift, TimeEntry

admin.site.register(Employee)
admin.site.register(Shift)
admin.site.register(TimeEntry)
