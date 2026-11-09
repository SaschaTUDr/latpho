from decimal import Decimal

from django import forms


class AssessmentForm(forms.Form):
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)

    def __init__(self, *args, subtasks, marks=None, version=0, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial['version'] = version
        self.subtasks = subtasks
        marks = marks or {}
        self.rows = []
        for subtask in subtasks:
            value_key = f'mark_{subtask.pk}'
            comment_key = f'comment_{subtask.pk}'
            absent_key = f'no_submission_{subtask.pk}'
            mark = marks.get(subtask.pk)
            self.fields[value_key] = forms.DecimalField(
                label=f'{subtask.label} mark', required=False, min_value=Decimal(0),
                max_value=subtask.maximum, max_digits=6, decimal_places=2,
                widget=forms.NumberInput(attrs={
                    'step': str(subtask.increment), 'inputmode': 'decimal', 'class': 'mark-input',
                }),
            )
            self.fields[comment_key] = forms.CharField(
                label=f'{subtask.label} comment', required=False, max_length=2000,
                widget=forms.Textarea(attrs={'rows': 2}),
            )
            self.fields[absent_key] = forms.BooleanField(
                label=f'{subtask.label}: no submission', required=False,
                widget=forms.CheckboxInput(attrs={'class': 'no-submission-input'}),
            )
            if mark:
                self.initial[value_key] = mark.value
                self.initial[comment_key] = mark.comment
                self.initial[absent_key] = mark.no_submission
            self.rows.append({'subtask': subtask, 'value': self[value_key], 'comment': self[comment_key],
                              'no_submission': self[absent_key]})

    def clean(self):
        cleaned = super().clean()
        for subtask in self.subtasks:
            key = f'mark_{subtask.pk}'
            value = cleaned.get(key)
            if cleaned.get(f'no_submission_{subtask.pk}') and value is not None:
                self.add_error(key, 'Clear the mark or untick No submission.')
            if value is not None and value % subtask.increment:
                self.add_error(key, f'Use increments of {subtask.increment}.')
        return cleaned

    def mark_entries(self):
        return {subtask.pk: {
            'value': self.cleaned_data[f'mark_{subtask.pk}'],
            'comment': self.cleaned_data[f'comment_{subtask.pk}'],
            'no_submission': self.cleaned_data[f'no_submission_{subtask.pk}'],
        } for subtask in self.subtasks}


class ReopenForm(forms.Form):
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    reason = forms.CharField(label='Reason for reopening', max_length=1000,
                             widget=forms.Textarea(attrs={'rows': 3}))
