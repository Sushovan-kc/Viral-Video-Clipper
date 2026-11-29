from django.db import models
from django.core.validators import MinValueValidator


class VideoProject(models.Model):
    class Status(models.TextChoices):
        UPLOADED = 'UPLOADED'
        VALIDATING = 'VALIDATING'
        READY = 'READY'
        QUEUED = 'QUEUED'
        PROCESSING = 'PROCESSING'
        COMPLETED = 'COMPLETED'
        COMPLETED_WITH_ERRORS = 'COMPLETED_WITH_ERRORS'
        FAILED = 'FAILED'

    title = models.CharField(max_length=200)
    source_video = models.FileField(upload_to='uploads/')
    timestamp_file = models.FileField(upload_to='uploads/', blank=True, null=True)
    video_duration = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    video_width = models.IntegerField(null=True, blank=True)
    video_height = models.IntegerField(null=True, blank=True)
    frame_rate = models.CharField(max_length=30, blank=True)
    video_codec = models.CharField(max_length=100, blank=True)
    audio_codec = models.CharField(max_length=100, blank=True)
    has_audio = models.BooleanField(default=False)
    invalid_entries = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.UPLOADED)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title


class ClipTimestamp(models.Model):
    project = models.ForeignKey(VideoProject, related_name='timestamps', on_delete=models.CASCADE)
    clip_number = models.PositiveIntegerField()
    title = models.CharField(max_length=300, blank=True)
    original_start_time = models.CharField(max_length=50, blank=True)
    original_end_time = models.CharField(max_length=50, blank=True)
    edited_start_time = models.DecimalField(max_digits=12, decimal_places=3)
    edited_end_time = models.DecimalField(max_digits=12, decimal_places=3)
    is_selected = models.BooleanField(default=True)
    source_line_number = models.PositiveIntegerField(null=True, blank=True)
    parse_status = models.CharField(max_length=20, default='VALID')
    validation_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['clip_number', 'id']


class VideoClip(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING'
        PROCESSING = 'PROCESSING'
        COMPLETED = 'COMPLETED'
        FAILED = 'FAILED'
        SKIPPED = 'SKIPPED'

    project = models.ForeignKey(VideoProject, related_name='clips', on_delete=models.CASCADE)
    clip_timestamp = models.ForeignKey(ClipTimestamp, related_name='outputs', null=True, blank=True, on_delete=models.SET_NULL)
    clip_title = models.CharField(max_length=300)
    start_time = models.DecimalField(max_digits=12, decimal_places=3)
    end_time = models.DecimalField(max_digits=12, decimal_places=3)
    duration = models.DecimalField(max_digits=12, decimal_places=3)
    video_file = models.FileField(upload_to='outputs/', blank=True)
    audio_file = models.FileField(upload_to='outputs/', blank=True)
    video_status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    audio_status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
