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
    full_video_srt = models.FileField(upload_to='uploads/', blank=True, null=True)
    thumbnail = models.ImageField(upload_to='thumbnails/', blank=True)
    srt_validation_status = models.CharField(max_length=20, default='NOT_PROVIDED', blank=True)
    srt_validation_error = models.TextField(blank=True)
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
    thumbnail = models.ImageField(upload_to='thumbnails/', blank=True)
    video_status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    audio_status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class ShortFormConversion(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING'
        PROCESSING = 'PROCESSING'
        COMPLETED = 'COMPLETED'
        FAILED = 'FAILED'
        SKIPPED = 'SKIPPED'

    clip = models.ForeignKey(VideoClip, related_name='short_conversions', on_delete=models.CASCADE)
    aspect_ratio = models.CharField(max_length=10, default='9:16')
    output_width = models.PositiveIntegerField(default=1080)
    output_height = models.PositiveIntegerField(default=1920)
    crop_mode = models.CharField(max_length=20, default='AUTO')
    selected_face_id = models.IntegerField(null=True, blank=True)
    manual_crop_position = models.FloatField(default=0.5)
    tracking_settings = models.JSONField(default=dict, blank=True)
    output_video = models.FileField(upload_to='outputs/', blank=True)
    thumbnail = models.ImageField(upload_to='thumbnails/', blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    progress = models.PositiveSmallIntegerField(default=0)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', '-id']


class SubtitleJob(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING'
        PROCESSING = 'PROCESSING'
        COMPLETED = 'COMPLETED'
        FAILED = 'FAILED'

    clip = models.ForeignKey(VideoClip, related_name='subtitle_jobs', on_delete=models.CASCADE)
    source_type = models.CharField(max_length=20, default='WHISPER')
    model_name = models.CharField(max_length=20, default='base')
    language = models.CharField(max_length=20, default='auto')
    processing_device = models.CharField(max_length=10, default='cpu')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    progress = models.PositiveSmallIntegerField(default=0)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', '-id']


class SubtitleSegment(models.Model):
    subtitle_job = models.ForeignKey(SubtitleJob, related_name='segments', on_delete=models.CASCADE)
    start_time = models.DecimalField(max_digits=12, decimal_places=3)
    end_time = models.DecimalField(max_digits=12, decimal_places=3)
    text = models.TextField()
    segment_order = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['segment_order', 'id']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_time__gt=models.F('start_time')),
                name='subtitle_end_after_start',
            )
        ]


class SubtitleFile(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING'
        COMPLETED = 'COMPLETED'
        FAILED = 'FAILED'

    project = models.ForeignKey(VideoProject, related_name='subtitle_files', on_delete=models.CASCADE)
    clip = models.ForeignKey(VideoClip, related_name='subtitle_files', on_delete=models.CASCADE)
    source_type = models.CharField(max_length=20)
    format = models.CharField(max_length=10)
    file = models.FileField(upload_to='outputs/')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.COMPLETED)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['clip_id', 'source_type', 'format', '-created_at']
