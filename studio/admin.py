from django.contrib import admin
from .models import VideoProject, ClipTimestamp, VideoClip

admin.site.register(VideoProject)
admin.site.register(ClipTimestamp)
admin.site.register(VideoClip)

# Register your models here.
