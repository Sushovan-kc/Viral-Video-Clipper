from django.contrib import admin
from .models import (
    VideoProject,
    ClipTimestamp,
    VideoClip,
    ShortFormConversion,
    SubtitleJob,
    SubtitleSegment,
)

admin.site.register(VideoProject)
admin.site.register(ClipTimestamp)
admin.site.register(VideoClip)
admin.site.register(ShortFormConversion)
admin.site.register(SubtitleJob)
admin.site.register(SubtitleSegment)

# Register your models here.
