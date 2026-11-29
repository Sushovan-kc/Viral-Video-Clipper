from django import forms
from django.conf import settings


class ProjectCreateForm(forms.Form):
    title = forms.CharField(max_length=200)
    video = forms.FileField()
    timestamp_file = forms.FileField()
    full_video_srt = forms.FileField(required=False)

    def clean_title(self):
        return " ".join(self.cleaned_data["title"].split())

    def clean_video(self):
        upload = self.cleaned_data["video"]
        if upload.size <= 0:
            raise forms.ValidationError("The video file is empty.")
        if upload.size > settings.MAX_UPLOAD_SIZE:
            raise forms.ValidationError("The video exceeds the configured upload limit.")
        if not upload.name.lower().endswith((".mp4", ".mkv", ".mov", ".avi")):
            raise forms.ValidationError("Unsupported video format. Use MP4, MKV, MOV, or AVI.")
        return upload

    def clean_timestamp_file(self):
        upload = self.cleaned_data["timestamp_file"]
        if upload.size <= 0:
            raise forms.ValidationError("The timestamp file is empty.")
        if upload.size > 5 * 1024 * 1024:
            raise forms.ValidationError("The timestamp file is too large.")
        if not upload.name.lower().endswith(".txt"):
            raise forms.ValidationError("Only .txt timestamp files are supported.")
        return upload

    def clean_full_video_srt(self):
        upload = self.cleaned_data.get("full_video_srt")
        if not upload:
            return None
        if upload.size <= 0:
            raise forms.ValidationError("The full-video SRT file is empty.")
        if upload.size > 5 * 1024 * 1024:
            raise forms.ValidationError("The full-video SRT file is too large.")
        if not upload.name.lower().endswith(".srt"):
            raise forms.ValidationError("Only .srt subtitle files are supported.")
        return upload
