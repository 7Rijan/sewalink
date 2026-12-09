import os
import re
import uuid

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout as auth_logout
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.text import get_valid_filename
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .forms import (
    AccountSettingsForm,
    HandymanProfileForm,
    IdentifierLoginForm,
    SignupDocumentsForm,
    SignupGeneralForm,
    SignupLocationForm,
    SignupRoleForm,
)
from .models import HandymanDocument, HandymanProfile, User

SIGNUP_SESSION_KEYS = (
    'signup_role',
    'signup_mobile',
    'signup_general',
    'signup_location',
    'signup_documents',
)
SIGNUP_DATA_KEYS = ('signup_general', 'signup_location', 'signup_documents')
VALID_SIGNUP_ROLES = {User.Role.CUSTOMER, User.Role.HANDYMAN}
PHOTO_UPLOAD_DIR = 'signup/photos'
DOCUMENT_UPLOAD_DIR = 'signup/documents'

HANDYMAN_STEPS = ('Account', 'Your details', 'Address', 'Documents', 'Review')
CUSTOMER_STEPS = ('Account', 'Your details', 'Address', 'Review')


def _save_upload(upload, directory: str) -> str:
    """Store an uploaded file under a unique name and return its relative path."""
    safe_name = get_valid_filename(os.path.basename(upload.name))
    path = os.path.join(directory, f'{uuid.uuid4().hex}_{safe_name}')
    return default_storage.save(path, upload)


def _delete_stored_file(path: str | None) -> None:
    if not path:
        return
    try:
        if default_storage.exists(path):
            default_storage.delete(path)
    except OSError:
        pass


def _display_name(path: str) -> str:
    """Show the original upload name without the uuid prefix."""
    name = os.path.basename(path)
    _, separator, original = name.partition('_')
    return original if separator and original else name


def _clear_wizard_data(request) -> None:
    """Drop saved step data and delete any files uploaded during signup."""
    general = request.session.get('signup_general') or {}
    _delete_stored_file(general.get('profile_photo'))
    for path in request.session.get('signup_documents') or []:
        _delete_stored_file(path)
    for key in SIGNUP_DATA_KEYS:
        request.session.pop(key, None)


def _clear_signup_session(request) -> None:
    """Clear wizard state after the account has been created."""
    for key in SIGNUP_SESSION_KEYS:
        request.session.pop(key, None)


def _signup_role(request) -> str | None:
    role = request.session.get('signup_role')
    return role if role in VALID_SIGNUP_ROLES else None


def _steps_for(role: str | None, current_step: int) -> list[dict]:
    if current_step == 1:
        # The first step always renders all five items so JavaScript can switch
        # between the four-step customer and five-step handyman progress bars.
        labels = HANDYMAN_STEPS
    elif role == User.Role.HANDYMAN:
        labels = HANDYMAN_STEPS
    else:
        labels = CUSTOMER_STEPS

    steps = []
    for index, label in enumerate(labels, start=1):
        if index < current_step:
            state = 'complete'
        elif index == current_step:
            state = 'current'
        else:
            state = 'upcoming'
        steps.append(
            {
                'number': index,
                'label': label,
                'state': state,
                'role': (
                    User.Role.HANDYMAN
                    if current_step == 1 and label == 'Documents'
                    else None
                ),
            }
        )
    return steps


def _wizard_context(
    role: str | None,
    current_step: int,
    heading: str,
    subtitle: str,
    back_url: str | None = None,
) -> dict:
    if role == User.Role.HANDYMAN:
        total_steps = len(HANDYMAN_STEPS)
    elif role == User.Role.CUSTOMER:
        total_steps = len(CUSTOMER_STEPS)
    else:
        total_steps = len(CUSTOMER_STEPS)

    return {
        'wizard_role': role or User.Role.CUSTOMER,
        'wizard_heading': heading,
        'wizard_subtitle': subtitle,
        'current_step': current_step,
        'total_steps': total_steps,
        'steps': _steps_for(role, current_step),
        'back_url': back_url,
    }


def _require_role(request, expected_role: str):
    role = _signup_role(request)
    if role is None:
        messages.error(request, 'Start your signup to continue.')
        return None, redirect('signup:start')
    if role != expected_role:
        messages.error(request, 'That step is not part of your signup.')
        return None, redirect('signup:start')
    return role, None


def _require_session_step(request, key: str, redirect_name: str):
    if not request.session.get(key):
        messages.error(request, 'Complete the previous step first.')
        return redirect(redirect_name)
    return None


def register_view(request):
    """Send legacy /accounts/register/ links to the new signup wizard."""
    role = request.GET.get('role', '').upper()
    target = reverse('signup:start')
    if role in VALID_SIGNUP_ROLES:
        target = f'{target}?role={role}'
    return redirect(target)


def signup_start_view(request):
    """Step 1: choose a role and enter a unique mobile number."""
    if request.user.is_authenticated:
        return redirect('services:home')

    existing_role = _signup_role(request)
    initial = {'mobile_number': request.session.get('signup_mobile', '')}
    if existing_role:
        initial['role'] = existing_role

    requested_role = request.GET.get('role', '').upper()
    if request.method == 'GET' and requested_role in VALID_SIGNUP_ROLES:
        initial['role'] = requested_role

    if request.method == 'POST':
        form = SignupRoleForm(request.POST)
        if form.is_valid():
            role = form.cleaned_data['role']
            mobile = form.cleaned_data['mobile_number']

            if existing_role and role != existing_role:
                _clear_wizard_data(request)
                _clear_signup_session(request)

            request.session['signup_role'] = role
            request.session['signup_mobile'] = mobile

            if role == User.Role.HANDYMAN:
                return redirect('signup:handyman_general')
            return redirect('signup:customer_general')
    else:
        form = SignupRoleForm(initial=initial)

    submitted_role = form['role'].value() if request.method == 'POST' else None
    if submitted_role not in VALID_SIGNUP_ROLES:
        submitted_role = None
    display_role = submitted_role or initial.get('role') or existing_role
    context = _wizard_context(
        display_role,
        1,
        'Create your account',
        'Choose how you want to use SewaLink and enter your Nepal mobile number to get started.',
    )
    context['form'] = form
    context['display_role'] = display_role or User.Role.CUSTOMER
    return render(request, 'accounts/signup/start.html', context)


def _save_general_step(request, role: str):
    existing = request.session.get('signup_general') or {}
    form = SignupGeneralForm(request.POST, request.FILES, role=role)
    if not form.is_valid():
        return form, None

    data = dict(existing)
    photo = form.cleaned_data.get('profile_photo')
    if photo:
        _delete_stored_file(data.get('profile_photo'))
        data['profile_photo'] = _save_upload(photo, PHOTO_UPLOAD_DIR)

    data.update(
        {
            'first_name': form.cleaned_data['first_name'].strip(),
            'last_name': form.cleaned_data['last_name'].strip(),
            'email': form.cleaned_data['email'].strip(),
            'password': form.cleaned_data['password1'],
        }
    )
    if role == User.Role.HANDYMAN:
        data['skills'] = list(form.cleaned_data['skills'])
    else:
        data.pop('skills', None)

    request.session['signup_general'] = data
    return form, data


def _signup_general_view(request, role: str):
    _, response = _require_role(request, role)
    if response:
        return response

    existing = request.session.get('signup_general') or {}
    if request.method == 'POST':
        form, saved = _save_general_step(request, role)
        if saved is not None:
            if role == User.Role.HANDYMAN:
                return redirect('signup:handyman_address')
            return redirect('signup:customer_address')
    else:
        initial = {
            key: value
            for key, value in existing.items()
            if key not in {'profile_photo', 'password'}
        }
        if role == User.Role.CUSTOMER:
            initial.pop('skills', None)
        elif isinstance(initial.get('skills'), list):
            initial['skills'] = ', '.join(initial['skills'])
        form = SignupGeneralForm(initial=initial, role=role)

    is_handyman = role == User.Role.HANDYMAN
    if is_handyman:
        context = _wizard_context(
            role,
            2,
            'Tell us about yourself',
            'Add your name, contact email, photo and the skills you offer.',
            reverse('signup:start'),
        )
    else:
        context = _wizard_context(
            role,
            2,
            'Tell us about yourself',
            'Add your name, contact email and a profile photo if you like.',
            reverse('signup:start'),
        )

    context.update(
        {
            'form': form,
            'existing_photo_url': (
                default_storage.url(existing['profile_photo'])
                if existing.get('profile_photo')
                else ''
            ),
        }
    )
    template = 'accounts/signup/general.html'
    return render(request, template, context)


def handyman_general_view(request):
    return _signup_general_view(request, User.Role.HANDYMAN)


def customer_general_view(request):
    return _signup_general_view(request, User.Role.CUSTOMER)


def _signup_address_view(request, role: str):
    _, response = _require_role(request, role)
    if response:
        return response

    if role == User.Role.HANDYMAN:
        missing = _require_session_step(
            request, 'signup_general', 'signup:handyman_general'
        )
        next_url = 'signup:handyman_documents'
        back_url = 'signup:handyman_general'
    else:
        missing = _require_session_step(
            request, 'signup_general', 'signup:customer_general'
        )
        next_url = 'signup:customer_overview'
        back_url = 'signup:customer_general'
    if missing:
        return missing

    existing = request.session.get('signup_location') or {}
    if request.method == 'POST':
        form = SignupLocationForm(request.POST)
        if form.is_valid():
            request.session['signup_location'] = {
                'address_text': form.cleaned_data['address_text'].strip(),
                'latitude': form.cleaned_data['latitude'],
                'longitude': form.cleaned_data['longitude'],
            }
            return redirect(next_url)
    else:
        form = SignupLocationForm(initial=existing)

    context = _wizard_context(
        role,
        3,
        'Where are you based?',
        'Drop a pin on the map so nearby customers and jobs can find you.',
        reverse(back_url),
    )
    context.update(
        {
            'form': form,
        }
    )
    template = 'accounts/signup/address.html'
    return render(request, template, context)


def handyman_address_view(request):
    return _signup_address_view(request, User.Role.HANDYMAN)


def customer_address_view(request):
    return _signup_address_view(request, User.Role.CUSTOMER)


def handyman_documents_view(request):
    """Step 4 (handymen only): upload one to three verification documents."""
    _, response = _require_role(request, User.Role.HANDYMAN)
    if response:
        return response

    missing = _require_session_step(
        request, 'signup_location', 'signup:handyman_address'
    )
    if missing:
        return missing

    stored_documents = list(request.session.get('signup_documents') or [])
    if request.method == 'POST':
        form = SignupDocumentsForm(request.POST, request.FILES)
        if form.is_valid():
            uploaded = form.cleaned_data['documents']
            if not uploaded and not stored_documents:
                form.add_error('documents', 'Upload at least one document.')
            else:
                if uploaded:
                    for path in stored_documents:
                        _delete_stored_file(path)
                    stored_documents = [
                        _save_upload(document, DOCUMENT_UPLOAD_DIR)
                        for document in uploaded
                    ]
                    request.session['signup_documents'] = stored_documents
                return redirect('signup:handyman_overview')
    else:
        form = SignupDocumentsForm()

    context = _wizard_context(
        User.Role.HANDYMAN,
        4,
        'Upload your documents',
        'Add your ID or trade certificates so customers know you are verified.',
        reverse('signup:handyman_address'),
    )
    context.update(
        {
            'form': form,
            'stored_documents': [
                {
                    'name': _display_name(path),
                    'url': default_storage.url(path),
                }
                for path in stored_documents
            ],
        }
    )
    return render(request, 'accounts/signup/documents.html', context)


def _unique_username(mobile_number: str) -> str:
    base = re.sub(r'\D', '', mobile_number) or 'sewalink'
    candidate = base[:140]
    suffix = 1
    while User.objects.filter(username=candidate).exists():
        suffix += 1
        candidate = f'{base[:135]}-{suffix}'
    return candidate


def _create_account_from_session(request, role: str) -> User:
    general = request.session['signup_general']
    location = request.session['signup_location']
    mobile_number = request.session['signup_mobile']

    with transaction.atomic():
        user = User(
            username=_unique_username(mobile_number),
            first_name=general['first_name'],
            last_name=general['last_name'],
            email=general['email'],
            role=role,
            mobile_number=mobile_number,
            address_text=location['address_text'],
        )
        if general.get('profile_photo'):
            user.profile_photo = general['profile_photo']
        password = general.get('password')
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save()

        if role == User.Role.HANDYMAN:
            profile, _ = HandymanProfile.objects.get_or_create(user=user)
            profile.skills = ', '.join(general.get('skills') or [])
            profile.location = location['address_text']
            profile.latitude = location['latitude']
            profile.longitude = location['longitude']
            profile.is_available = True
            profile.save()

            for path in request.session.get('signup_documents') or []:
                HandymanDocument.objects.create(user=user, file=path)

    return user


def _signup_overview_view(request, role: str):
    _, response = _require_role(request, role)
    if response:
        return response

    if role == User.Role.HANDYMAN:
        general_url = 'signup:handyman_general'
        address_url = 'signup:handyman_address'
        documents_url = 'signup:handyman_documents'
        back_name = 'signup:handyman_documents'
        current_step = 5
    else:
        general_url = 'signup:customer_general'
        address_url = 'signup:customer_address'
        documents_url = None
        back_name = 'signup:customer_address'
        current_step = 4

    missing = _require_session_step(request, 'signup_general', general_url)
    if missing:
        return missing
    missing = _require_session_step(request, 'signup_location', address_url)
    if missing:
        return missing
    if documents_url and not request.session.get('signup_documents'):
        messages.error(request, 'Upload at least one document first.')
        return redirect(documents_url)

    general = request.session['signup_general']
    location = request.session['signup_location']
    stored_documents = request.session.get('signup_documents') or []

    if request.method == 'POST':
        try:
            user = _create_account_from_session(request, role)
        except IntegrityError:
            messages.error(
                request,
                'That mobile number was just used to create an account. Try another number.',
            )
            return redirect('signup:start')

        _clear_signup_session(request)
        login(request, user, backend='accounts.backends.EmailOrMobileBackend')
        messages.success(
            request,
            f'Welcome to SewaLink, {user.first_name or user.username}!',
        )
        if role == User.Role.HANDYMAN:
            return redirect(f"{reverse('services:home')}#open-requests")
        return redirect('services:home')

    context = _wizard_context(
        role,
        current_step,
        'Review and confirm',
        'Check your details before we create your SewaLink account.',
        reverse(back_name),
    )
    context.update(
        {
            'general': general,
            'location': location,
            'mobile': request.session.get('signup_mobile', ''),
            'profile_photo_url': (
                default_storage.url(general['profile_photo'])
                if general.get('profile_photo')
                else ''
            ),
            'documents': [
                {
                    'name': _display_name(path),
                    'url': default_storage.url(path),
                }
                for path in stored_documents
            ],
            'skills': general.get('skills') or [],
            'general_url': general_url,
            'address_url': address_url,
            'role_label': 'Individual Handyman' if role == User.Role.HANDYMAN else 'Customer',
        }
    )
    template = 'accounts/signup/overview.html'
    return render(request, template, context)


def handyman_overview_view(request):
    return _signup_overview_view(request, User.Role.HANDYMAN)


def customer_overview_view(request):
    return _signup_overview_view(request, User.Role.CUSTOMER)


@login_required
def account_view(request):
    """Allow a logged-in user to view and update their account details."""
    if request.method == 'POST':
        form = AccountSettingsForm(request.POST, request.FILES, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, 'Account details updated.')
            return redirect('accounts:account')
    else:
        form = AccountSettingsForm(instance=request.user)

    context = {'form': form}
    if request.user.is_handyman:
        context['handyman_profile'] = HandymanProfile.objects.filter(user=request.user).first()
    else:
        from services.models import ServiceRequest

        context.update(
            {
                'customer_dashboard': True,
                'customer_active_nav': 'profile',
                'pending_requests_count': ServiceRequest.objects.filter(
                    customer=request.user,
                    status__in=[ServiceRequest.Status.OPEN, ServiceRequest.Status.ASSIGNED],
                ).count(),
            }
        )
    return render(request, 'accounts/account.html', context)


@login_required
def handyman_profile_view(request):
    """Allow a logged-in handyman to update their profile details."""
    if not request.user.is_handyman:
        raise PermissionDenied('Only handyman accounts have a handyman profile.')

    from reviews.models import Review
    from services.models import ServiceRequest

    profile, _ = HandymanProfile.objects.get_or_create(user=request.user)
    if request.method == 'POST':
        form = HandymanProfileForm(request.POST, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, 'Handyman profile updated.')
            return redirect('accounts:profile')
    else:
        form = HandymanProfileForm(instance=profile)

    raw_skills = [s.strip() for s in profile.skills.split(',') if s.strip()]
    handyman_specialty = f'{raw_skills[0]} Specialist' if raw_skills else 'Service Provider'
    documents = [
        {
            'id': doc.pk,
            'name': _display_name(doc.file.name),
            'url': doc.file.url if doc.file else '',
        }
        for doc in HandymanDocument.objects.filter(user=request.user)
    ]
    completed_jobs_count = ServiceRequest.objects.filter(
        assigned_handyman=profile,
        status__in=[ServiceRequest.Status.COMPLETED, ServiceRequest.Status.REVIEWED],
    ).count()
    review_count = Review.objects.filter(handyman=request.user).count()
    open_requests_count = ServiceRequest.objects.filter(
        status=ServiceRequest.Status.OPEN
    ).count()

    return render(
        request,
        'accounts/profile.html',
        {
            'form': form,
            'profile': profile,
            'handyman_dashboard': True,
            'handyman_active_nav': 'profile',
            'handyman_profile': profile,
            'handyman_specialty': handyman_specialty,
            'documents': documents,
            'completed_jobs_count': completed_jobs_count,
            'review_count': review_count,
            'open_requests_count': open_requests_count,
        },
    )


@login_required
@require_POST
def toggle_availability_view(request):
    """Toggle a handyman's online/available status from the dashboard."""
    if not request.user.is_handyman:
        raise PermissionDenied('Only handyman accounts can toggle availability.')

    profile, _ = HandymanProfile.objects.get_or_create(user=request.user)
    profile.is_available = not profile.is_available
    profile.save(update_fields=['is_available'])
    status_label = 'Online' if profile.is_available else 'Offline'
    messages.success(request, f'You are now {status_label}.')
    return redirect('services:home')


def for_providers_view(request):
    """Redirect legacy For Providers route to the homepage section."""
    return redirect(f"{reverse('services:home')}#for-providers")


class SewaLinkLoginView(auth_views.LoginView):
    """Login view supporting email/phone identifier and Remember Me."""

    template_name = 'accounts/login.html'
    redirect_authenticated_user = True
    authentication_form = IdentifierLoginForm

    def form_valid(self, form):
        response = super().form_valid(form)
        if not form.cleaned_data.get('remember_me'):
            self.request.session.set_expiry(0)
        else:
            self.request.session.set_expiry(settings.SESSION_COOKIE_AGE)
        return response


@never_cache
@require_POST
def logout_view(request):
    """Log the user out, flush the session, and delete the session cookie."""
    auth_logout(request)
    # Flush all session data and delete the cookie from the browser.
    request.session.flush()
    messages.success(request, 'You have been logged out.')
    response = redirect('services:home')
    response.delete_cookie(settings.SESSION_COOKIE_NAME)
    response.delete_cookie(settings.CSRF_COOKIE_NAME)
    return response
