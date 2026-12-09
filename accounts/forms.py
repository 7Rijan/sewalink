import os
import re

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from .models import HandymanProfile, User

SKILL_CHOICES = (
    ('Plumbing', 'Plumbing'),
    ('Electrical', 'Electrical'),
    ('Carpentry', 'Carpentry'),
    ('Painting', 'Painting'),
    ('Cleaning', 'Cleaning'),
    ('Appliance Repair', 'Appliance Repair'),
    ('Masonry', 'Masonry'),
    ('AC & Refrigeration', 'AC & Refrigeration'),
    ('Gardening', 'Gardening'),
    ('Pest Control', 'Pest Control'),
)

SKILL_SUGGESTIONS = [label for _, label in SKILL_CHOICES]

MOBILE_CHARACTERS_RE = re.compile(r'^\+?[\d\s\-()]+$')
MOBILE_RE = re.compile(r'^\+?\d{7,15}$')
PHOTO_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp', 'gif'}
DOCUMENT_EXTENSIONS = {'pdf', 'jpg', 'jpeg', 'png'}


def normalize_mobile(value: str) -> str:
    """Remove spaces and punctuation so duplicate checks are reliable."""
    return re.sub(r'[\s\-()]', '', (value or '').strip())


def _validate_upload(upload, allowed_extensions: set[str], max_megabytes: int) -> None:
    extension = os.path.splitext(upload.name)[1].lower().lstrip('.')
    if extension not in allowed_extensions:
        readable = ', '.join(sorted(f'.{item}' for item in allowed_extensions))
        raise ValidationError(f'Unsupported file type. Use one of: {readable}.')
    if upload.size > max_megabytes * 1024 * 1024:
        raise ValidationError(f'File is too large. The limit is {max_megabytes} MB.')


class SignupRoleForm(forms.Form):
    """Step 1: choose a role and provide the mobile number used as the login."""

    role = forms.ChoiceField(
        choices=(
            (User.Role.CUSTOMER, 'Customer'),
            (User.Role.HANDYMAN, 'Individual Handyman'),
        ),
        widget=forms.RadioSelect,
        error_messages={'required': 'Choose how you want to use SewaLink.'},
    )
    mobile_number = forms.CharField(
        max_length=15,
        widget=forms.TextInput(
            attrs={
                'type': 'tel',
                'placeholder': '98XXXXXXXX',
                'autocomplete': 'tel',
                'inputmode': 'numeric',
                'maxlength': '15',
            }
        ),
        error_messages={'required': 'Enter your mobile number.'},
    )
    terms_accepted = forms.BooleanField(
        error_messages={
            'required': 'Please accept the Terms of Service to continue.',
        },
    )

    def clean_mobile_number(self) -> str:
        raw_value = self.cleaned_data['mobile_number'].strip()
        if not MOBILE_CHARACTERS_RE.match(raw_value):
            raise ValidationError('Use digits only, optionally starting with +.')

        value = normalize_mobile(raw_value)
        if not MOBILE_RE.match(value):
            raise ValidationError('Enter a valid mobile number with 7 to 15 digits.')

        if User.objects.filter(mobile_number=value).exists():
            raise ValidationError('An account with this mobile number already exists.')

        return value


class SignupGeneralForm(forms.Form):
    """Step 2: basic profile details for either role."""

    profile_photo = forms.ImageField(
        required=False,
        widget=forms.FileInput(attrs={'accept': 'image/*'}),
        help_text='Optional. JPG, PNG, WEBP or GIF up to 5 MB.',
    )
    first_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={'autocomplete': 'given-name'}),
    )
    last_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={'autocomplete': 'family-name'}),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={'autocomplete': 'email'}),
    )
    password1 = forms.CharField(
        label='Password',
        strip=False,
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
        help_text='Use at least 8 characters.',
    )
    password2 = forms.CharField(
        label='Confirm password',
        strip=False,
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
    )
    skills = forms.CharField(
        required=False,
        widget=forms.HiddenInput(attrs={'id': 'id_skills'}),
    )

    def __init__(self, *args, role: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.role = role
        self.skill_suggestions = SKILL_SUGGESTIONS
        if role == User.Role.HANDYMAN:
            self.fields['skills'].required = True
            self.fields['skills'].error_messages['required'] = 'Add at least one skill.'
        else:
            self.fields.pop('skills')

    def clean_profile_photo(self):
        photo = self.cleaned_data.get('profile_photo')
        if photo:
            _validate_upload(photo, PHOTO_EXTENSIONS, 5)
        return photo

    def clean(self):
        cleaned_data = super().clean()
        password1 = cleaned_data.get('password1')
        password2 = cleaned_data.get('password2')

        if password1 and password2 and password1 != password2:
            self.add_error('password2', 'The two password fields didn’t match.')

        if password1 and not self.errors.get('password1'):
            try:
                validate_password(password1)
            except ValidationError as exc:
                self.add_error('password1', exc)

        return cleaned_data

    def clean_skills(self):
        raw = self.cleaned_data.get('skills', '')
        if self.role != User.Role.HANDYMAN:
            return []

        parts = [part.strip() for part in re.split(r'[\n,]+', raw) if part.strip()]
        skills: list[str] = []
        seen: set[str] = set()
        for part in parts:
            key = part.casefold()
            if key in seen:
                continue
            seen.add(key)
            skills.append(part[:50])

        if not skills:
            raise ValidationError('Add at least one skill.')
        if len(skills) > 15:
            raise ValidationError('Add at most 15 skills.')
        return skills


class SignupLocationForm(forms.Form):
    """Step 3: address and map coordinates."""

    address_text = forms.CharField(
        max_length=255,
        widget=forms.TextInput(
            attrs={
                'placeholder': 'e.g. Jhamsikhel, Lalitpur',
                'autocomplete': 'street-address',
            }
        ),
    )
    latitude = forms.FloatField(
        min_value=-90.0,
        max_value=90.0,
        widget=forms.NumberInput(
            attrs={'step': 'any', 'placeholder': 'e.g. 27.6710', 'inputmode': 'decimal'}
        ),
    )
    longitude = forms.FloatField(
        min_value=-180.0,
        max_value=180.0,
        widget=forms.NumberInput(
            attrs={'step': 'any', 'placeholder': 'e.g. 85.3240', 'inputmode': 'decimal'}
        ),
    )


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """FileField that accepts and validates a list of uploaded files."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault(
            'widget',
            MultipleFileInput(attrs={'accept': '.pdf,.jpg,.jpeg,.png'}),
        )
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single_file_clean = super().clean
        if isinstance(data, (list, tuple)):
            cleaned = [single_file_clean(item, initial) for item in data]
        else:
            cleaned = [single_file_clean(data, initial)]
        return [item for item in cleaned if item]


class SignupDocumentsForm(forms.Form):
    """Step 4 (handymen): upload one to three verification documents."""

    documents = MultipleFileField(
        required=False,
        help_text='Upload 1 to 3 files (PDF, JPG or PNG, up to 10 MB each).',
    )

    def clean_documents(self):
        documents = self.cleaned_data.get('documents') or []
        if len(documents) > 3:
            raise ValidationError('Upload at most 3 documents.')
        for document in documents:
            _validate_upload(document, DOCUMENT_EXTENSIONS, 10)
        return documents


class AccountSettingsForm(forms.ModelForm):
    """Allow any logged-in user to update their account details."""

    mobile_number = forms.CharField(
        max_length=15,
        required=True,
        widget=forms.TextInput(
            attrs={
                'type': 'tel',
                'autocomplete': 'tel',
                'inputmode': 'tel',
            }
        ),
    )

    class Meta:
        model = User
        fields = ('first_name', 'last_name', 'email', 'mobile_number', 'address_text', 'profile_photo')
        widgets = {
            'first_name': forms.TextInput(attrs={'autocomplete': 'given-name'}),
            'last_name': forms.TextInput(attrs={'autocomplete': 'family-name'}),
            'email': forms.EmailInput(attrs={'autocomplete': 'email'}),
            'address_text': forms.TextInput(attrs={'autocomplete': 'street-address'}),
            'profile_photo': forms.FileInput(
                attrs={
                    'accept': 'image/*',
                    'id': 'id_profile_photo',
                    'class': 'account-photo-input',
                }
            ),
        }

    def clean_mobile_number(self) -> str:
        raw_value = self.cleaned_data['mobile_number'].strip()
        if not MOBILE_CHARACTERS_RE.match(raw_value):
            raise ValidationError('Use digits only, optionally starting with +.')

        value = normalize_mobile(raw_value)
        if not MOBILE_RE.match(value):
            raise ValidationError('Enter a valid mobile number with 7 to 15 digits.')

        qs = User.objects.filter(mobile_number=value)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError('An account with this mobile number already exists.')
        return value

    def clean_profile_photo(self):
        photo = self.cleaned_data.get('profile_photo')
        if photo:
            _validate_upload(photo, PHOTO_EXTENSIONS, 5)
        return photo


class HandymanProfileForm(forms.ModelForm):
    """Form for handymen to manage their profile and availability."""

    class Meta:
        model = HandymanProfile
        fields = ('skills', 'hourly_rate', 'location', 'latitude', 'longitude', 'is_available')
        widgets = {
            'skills': forms.TextInput(attrs={'placeholder': 'e.g. Plumbing, Electrical, Carpentry'}),
            'location': forms.TextInput(attrs={'placeholder': 'e.g. Patan, Lalitpur'}),
            'latitude': forms.NumberInput(attrs={'step': 'any', 'placeholder': 'e.g. 27.6710'}),
            'longitude': forms.NumberInput(attrs={'step': 'any', 'placeholder': 'e.g. 85.3240'}),
        }


class IdentifierLoginForm(AuthenticationForm):
    """Login form that accepts email, mobile number, or username."""

    username = forms.CharField(
        label='Email or Phone Number',
        widget=forms.TextInput(attrs={
            'autofocus': True,
            'autocomplete': 'username',
            'placeholder': 'you@example.com or 98XXXXXXXX',
        }),
    )
    password = forms.CharField(
        label='Password',
        strip=False,
        widget=forms.PasswordInput(attrs={
            'autocomplete': 'current-password',
            'placeholder': 'Enter your password',
        }),
    )
    remember_me = forms.BooleanField(
        required=False,
        initial=True,
        label='Remember me',
    )

    error_messages = {
        **AuthenticationForm.error_messages,
        'invalid_login': (
            'Please enter a correct email/phone number and password. '
            'Note that the password field is case-sensitive.'
        ),
    }
