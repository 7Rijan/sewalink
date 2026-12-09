from django import forms

from .models import ServiceRequest


SERVICE_CATEGORY_CHOICES = (
    ('', 'Select a category'),
    ('Plumbing', 'Plumbing'),
    ('Electrical', 'Electrical'),
    ('Carpentry', 'Carpentry'),
    ('Painting', 'Painting'),
    ('Cleaning', 'Cleaning'),
    ('Appliance Repair', 'Appliance Repair'),
    ('AC Repair', 'AC & Appliances'),
    ('Computer Repair', 'Computer Repair'),
    ('Masonry', 'Masonry'),
    ('Gardening', 'Gardening'),
    ('Pest Control', 'Pest Control'),
    ('Other', 'Other'),
)


class ServiceRequestForm(forms.ModelForm):
    """Form for customers to post a new service request."""

    skill_type = forms.ChoiceField(
        required=False,
        choices=SERVICE_CATEGORY_CHOICES,
        label='Service Category',
    )

    class Meta:
        model = ServiceRequest
        fields = ('title', 'skill_type', 'description', 'location_text', 'latitude', 'longitude', 'preferred_date', 'initial_price')
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'e.g., Kitchen Tap Installation'}),
            'description': forms.Textarea(
                attrs={
                    'rows': 4,
                    'maxlength': '500',
                    'placeholder': 'Describe your issue or the work you need help with...',
                }
            ),
            'location_text': forms.TextInput(attrs={'placeholder': 'e.g., Maitidevi, Kathmandu'}),
            'latitude': forms.NumberInput(attrs={'step': 'any', 'placeholder': 'e.g. 27.6766'}),
            'longitude': forms.NumberInput(attrs={'step': 'any', 'placeholder': 'e.g. 85.3119'}),
            'preferred_date': forms.DateInput(attrs={'type': 'date'}),
            'initial_price': forms.NumberInput(attrs={'step': '0.01', 'min': '0', 'placeholder': 'e.g. 1500.00'}),
        }
