document.addEventListener('DOMContentLoaded', () => {
    const escapeHtml = (value) => {
        const div = document.createElement('div');
        div.textContent = value == null ? '' : String(value);
        return div.innerHTML;
    };

    // Theme switching with a saved preference and system-preference fallback.
    const THEME_KEY = 'sewalink-theme';
    const themeToggle = document.getElementById('theme-toggle');
    const themeMedia = window.matchMedia
        ? window.matchMedia('(prefers-color-scheme: dark)')
        : null;

    const getStoredTheme = () => {
        try {
            const stored = localStorage.getItem(THEME_KEY);
            return stored === 'light' || stored === 'dark' ? stored : null;
        } catch (error) {
            return null;
        }
    };

    const applyTheme = (theme) => {
        document.documentElement.setAttribute('data-theme', theme);
        if (!themeToggle) return;
        const next = theme === 'dark' ? 'light' : 'dark';
        themeToggle.setAttribute('aria-label', `Switch to ${next} theme`);
        themeToggle.setAttribute('title', `Switch to ${next} theme`);
        themeToggle.setAttribute('aria-pressed', theme === 'dark' ? 'true' : 'false');
        const label = themeToggle.querySelector('.theme-toggle-label');
        if (label) label.textContent = next === 'dark' ? 'Dark' : 'Light';
    };

    let activeTheme = document.documentElement.getAttribute('data-theme') === 'dark'
        ? 'dark'
        : 'light';
    applyTheme(activeTheme);

    if (themeToggle) {
        themeToggle.addEventListener('click', () => {
            activeTheme = activeTheme === 'dark' ? 'light' : 'dark';
            applyTheme(activeTheme);
            try {
                localStorage.setItem(THEME_KEY, activeTheme);
            } catch (error) {
                // The choice just won't persist if storage is unavailable.
            }
        });
    }

    if (themeMedia) {
        const handleSystemThemeChange = (event) => {
            if (getStoredTheme()) return;
            activeTheme = event.matches ? 'dark' : 'light';
            applyTheme(activeTheme);
        };
        if (typeof themeMedia.addEventListener === 'function') {
            themeMedia.addEventListener('change', handleSystemThemeChange);
        } else if (typeof themeMedia.addListener === 'function') {
            themeMedia.addListener(handleSystemThemeChange);
        }
    }

    // Mobile navigation toggle.
    const navToggle = document.getElementById('nav-toggle');
    const siteNav = document.getElementById('primary-nav');
    if (navToggle && siteNav) {
        const setNavOpen = (open) => {
            navToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
            navToggle.setAttribute('aria-label', open ? 'Close navigation menu' : 'Open navigation menu');
            navToggle.classList.toggle('is-open', open);
            siteNav.classList.toggle('is-open', open);
        };

        navToggle.addEventListener('click', () => {
            setNavOpen(navToggle.getAttribute('aria-expanded') !== 'true');
        });

        siteNav.querySelectorAll('a').forEach((link) => {
            link.addEventListener('click', () => setNavOpen(false));
        });

        document.addEventListener('click', (event) => {
            if (!event.target.closest('.navbar')) {
                setNavOpen(false);
            }
        });

        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape') {
                setNavOpen(false);
            }
        });

        window.addEventListener('resize', () => {
            if (window.innerWidth > 900) {
                setNavOpen(false);
            }
        });
    }

    // Toggle optional handyman profile fields on registration form.
    const roleInputs = document.querySelectorAll('input[name="role"]');
    const handymanSection = document.getElementById('handyman-extra-fields');

    if (roleInputs.length && handymanSection) {
        const syncHandymanFields = () => {
            const selected = document.querySelector('input[name="role"]:checked');
            const isHandyman = selected && selected.value === 'HANDYMAN';
            handymanSection.classList.toggle('is-hidden', !isHandyman);
        };

        roleInputs.forEach((input) => input.addEventListener('change', syncHandymanFields));
        syncHandymanFields();
    }

    // Allow dismissing alert banners cleanly.
    document.querySelectorAll('.alert-close').forEach((button) => {
        button.addEventListener('click', () => {
            const alert = button.closest('.alert');
            if (alert) {
                alert.remove();
            }
        });
    });

    // Default preferred_date minimum to today for smoother customer input.
    const today = new Date().toISOString().split('T')[0];
    ['id_preferred_date_from', 'id_preferred_date_to'].forEach((inputId) => {
        const input = document.getElementById(inputId);
        if (input && !input.getAttribute('min')) {
            input.setAttribute('min', today);
        }
    });

    // Account profile photo: click avatar to preview, then change photo.
    const photoInput = document.getElementById('id_profile_photo');
    const photoOpen = document.querySelector('[data-photo-open]');
    const photoLightbox = document.querySelector('[data-photo-lightbox]');
    if (photoInput) {
        const previews = Array.from(document.querySelectorAll('[data-photo-preview="id_profile_photo"]'));
        const emptyBadges = Array.from(document.querySelectorAll('[data-photo-empty]'));
        const fileName = document.querySelector('[data-photo-filename]');
        const lightboxImg = document.querySelector('[data-photo-lightbox-img]');
        const lightboxEmpty = document.querySelector('[data-photo-lightbox-empty]');

        const showLightbox = () => {
            if (!photoLightbox) return;
            photoLightbox.hidden = false;
            photoLightbox.setAttribute('aria-hidden', 'false');
        };
        const hideLightbox = () => {
            if (!photoLightbox) return;
            photoLightbox.hidden = true;
            photoLightbox.setAttribute('aria-hidden', 'true');
        };

        if (photoOpen) {
            photoOpen.addEventListener('click', showLightbox);
        }
        document.querySelectorAll('[data-photo-trigger="id_profile_photo"]').forEach((button) => {
            button.addEventListener('click', () => {
                if (photoLightbox) hideLightbox();
                photoInput.click();
            });
        });
        document.querySelectorAll('[data-photo-close]').forEach((button) => {
            button.addEventListener('click', hideLightbox);
        });
        if (photoLightbox) {
            photoLightbox.addEventListener('click', (event) => {
                if (event.target === photoLightbox) hideLightbox();
            });
            document.addEventListener('keydown', (event) => {
                if (event.key === 'Escape' && !photoLightbox.hidden) hideLightbox();
            });
        }

        photoInput.addEventListener('change', () => {
            const file = photoInput.files && photoInput.files[0];
            if (!file) return;
            const url = URL.createObjectURL(file);
            previews.forEach((img) => {
                img.src = url;
                img.hidden = false;
            });
            emptyBadges.forEach((el) => { el.hidden = true; });
            if (lightboxImg) {
                lightboxImg.src = url;
                lightboxImg.hidden = false;
            }
            if (lightboxEmpty) lightboxEmpty.hidden = true;
            if (fileName) {
                fileName.textContent = `Selected: ${file.name}. Save changes to keep it.`;
                fileName.hidden = false;
            }
            showLightbox();
        });
    }

    // Skill picker: typable input + dropdown suggestions stored as comma-separated values.
    const skillPicker = document.querySelector('[data-skill-picker]');
    if (skillPicker) {
        const hidden = skillPicker.querySelector('input[name="skills"]');
        const input = skillPicker.querySelector('[data-skill-input]');
        const tags = skillPicker.querySelector('[data-skill-tags]');
        const addBtn = skillPicker.querySelector('[data-skill-add]');

        const parseSkills = (value) =>
            (value || '')
                .split(/[\n,]+/)
                .map((s) => s.trim())
                .filter(Boolean);

        let skills = parseSkills(hidden ? hidden.value : '');

        const normalize = (value) => value.trim().toLowerCase();

        const sync = () => {
            if (hidden) hidden.value = skills.join(', ');
            if (!tags) return;
            tags.innerHTML = '';
            if (skills.length === 0) {
                const empty = document.createElement('span');
                empty.className = 'skills-empty';
                empty.textContent = 'No skills added yet.';
                tags.appendChild(empty);
            } else {
                skills.forEach((skill, index) => {
                    const chip = document.createElement('span');
                    chip.className = 'skill-tag';
                    chip.textContent = skill;

                    const remove = document.createElement('button');
                    remove.type = 'button';
                    remove.className = 'skill-tag-remove';
                    remove.setAttribute('aria-label', `Remove ${skill}`);
                    remove.textContent = '×';
                    remove.addEventListener('click', () => {
                        skills.splice(index, 1);
                        sync();
                    });

                    chip.appendChild(remove);
                    tags.appendChild(chip);
                });
            }

            skillPicker.querySelectorAll('[data-skill-suggestion]').forEach((button) => {
                const value = button.getAttribute('data-skill-suggestion') || '';
                const selected = skills.some((skill) => normalize(skill) === normalize(value));
                button.classList.toggle('is-selected', selected);
                button.setAttribute('aria-pressed', selected ? 'true' : 'false');
            });
        };

        const addSkill = (value) => {
            const parts = parseSkills(value);
            parts.forEach((part) => {
                if (skills.length >= 15) return;
                const exists = skills.some((skill) => normalize(skill) === normalize(part));
                if (!exists) skills.push(part.slice(0, 50));
            });
            if (input) input.value = '';
            sync();
        };

        if (addBtn) {
            addBtn.addEventListener('click', () => addSkill(input ? input.value : ''));
        }

        if (input) {
            input.addEventListener('keydown', (event) => {
                if (event.key === 'Enter' || event.key === ',') {
                    event.preventDefault();
                    addSkill(input.value);
                }
            });
        }

        skillPicker.querySelectorAll('[data-skill-suggestion]').forEach((button) => {
            button.addEventListener('click', () => {
                const value = button.getAttribute('data-skill-suggestion') || '';
                const index = skills.findIndex((skill) => normalize(skill) === normalize(value));
                if (index >= 0) {
                    skills.splice(index, 1);
                    sync();
                } else {
                    addSkill(value);
                }
            });
        });

        const form = skillPicker.closest('form');
        if (form) {
            form.addEventListener('submit', () => {
                if (input && input.value.trim()) {
                    addSkill(input.value);
                }
                sync();
            });
        }

        sync();
    }

    // Browser geolocation helper: fill coordinates and reverse-geocode the address.
    const reverseGeocode = async (lat, lon) => {
        const fetchWithTimeout = async (url, options = {}) => {
            const controller = new AbortController();
            const timer = setTimeout(() => controller.abort(), 6000);
            try {
                return await fetch(url, { ...options, signal: controller.signal });
            } finally {
                clearTimeout(timer);
            }
        };

        const collect = (values) => {
            const seen = [];
            values.forEach((value) => {
                const cleaned = (value || '').trim();
                if (cleaned && !seen.includes(cleaned)) seen.push(cleaned);
            });
            return seen.join(', ');
        };

        try {
            const response = await fetchWithTimeout(
                `https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=${lat}&lon=${lon}&zoom=18&addressdetails=1&accept-language=en`,
                { headers: { Accept: 'application/json' } }
            );
            if (response.ok) {
                const data = await response.json();
                const address = (data && data.address) || {};
                const label = collect([
                    address.road || address.pedestrian || address.footway,
                    address.neighbourhood || address.suburb || address.city_district || address.quarter || address.hamlet,
                    address.city || address.town || address.village || address.municipality || address.county,
                    address.state || address.province,
                ]);
                if (label) return label;
                if (data && data.display_name) return data.display_name;
            }
        } catch (error) {
            // Fall through to the backup geocoder.
        }

        try {
            const response = await fetchWithTimeout(
                `https://photon.komoot.io/reverse?lat=${lat}&lon=${lon}&limit=1&lang=en`
            );
            if (response.ok) {
                const data = await response.json();
                const props =
                    data && data.features && data.features[0] && data.features[0].properties;
                if (props) {
                    const label = collect([props.street, props.district, props.city, props.state]);
                    if (label) return label;
                }
            }
        } catch (error) {
            // Coordinates are still useful without a human-readable address.
        }

        return '';
    };

    document.querySelectorAll('[data-use-geolocation]').forEach((geoBtn) => {
        geoBtn.addEventListener('click', () => {
            const form = geoBtn.closest('form') || document;
            const findField = (id) =>
                form.querySelector(`#${id}`) || document.getElementById(id);
            const latInput = findField('id_latitude');
            const lonInput = findField('id_longitude');
            const locationInput =
                findField('id_location_text') || findField('id_address_text');
            const statusEl =
                form.querySelector('#geo-status') || document.getElementById('geo-status');

            const setStatus = (message, isError) => {
                if (!statusEl) return;
                statusEl.textContent = message;
                statusEl.classList.toggle('is-error', Boolean(isError));
            };

            if (!navigator.geolocation) {
                setStatus('Geolocation is not supported by this browser.', true);
                return;
            }

            geoBtn.disabled = true;
            setStatus('Detecting your location…');

            navigator.geolocation.getCurrentPosition(
                async (pos) => {
                    const lat = pos.coords.latitude;
                    const lon = pos.coords.longitude;
                    if (latInput) {
                        latInput.value = lat.toFixed(6);
                        latInput.dispatchEvent(new Event('change', { bubbles: true }));
                    }
                    if (lonInput) {
                        lonInput.value = lon.toFixed(6);
                        lonInput.dispatchEvent(new Event('change', { bubbles: true }));
                    }

                    setStatus('Location found. Looking up the address…');
                    const label = await reverseGeocode(lat, lon);

                    if (locationInput) {
                        if (label) {
                            locationInput.value = label;
                        } else if (!locationInput.value.trim()) {
                            locationInput.value = `Current location (${lat.toFixed(5)}, ${lon.toFixed(5)})`;
                        }
                        locationInput.dispatchEvent(new Event('change', { bubbles: true }));
                    }

                    setStatus(
                        label
                            ? 'Address filled from your current location.'
                            : 'Coordinates captured. Add a street or landmark if needed.'
                    );
                    geoBtn.disabled = false;
                },
                (error) => {
                    let message =
                        'Could not detect your location. Try again or type the address manually.';
                    if (error && error.code === 1) {
                        message =
                            'Location permission was denied. Allow it in your browser settings and try again.';
                    } else if (error && error.code === 2) {
                        message =
                            'Your location is unavailable right now. Try again or type the address manually.';
                    } else if (error && error.code === 3) {
                        message = 'Location detection timed out. Please try again.';
                    }
                    setStatus(message, true);
                    geoBtn.disabled = false;
                },
                { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 }
            );
        });
    });

    // Initialize Leaflet map on the signup address step.
    const signupMapEl = document.getElementById('signup-map');
    if (signupMapEl && typeof L !== 'undefined') {
        const latInput = document.getElementById(signupMapEl.dataset.latInput || 'id_latitude');
        const lngInput = document.getElementById(signupMapEl.dataset.lngInput || 'id_longitude');
        const toNumber = (value) => {
            const parsed = parseFloat(value);
            return Number.isFinite(parsed) ? parsed : null;
        };

        let startLat = toNumber(signupMapEl.dataset.lat);
        let startLng = toNumber(signupMapEl.dataset.lng);
        const hasStart = startLat != null && startLng != null;

        const map = L.map(signupMapEl).setView(
            hasStart ? [startLat, startLng] : [27.7172, 85.324],
            hasStart ? 15 : 12
        );
        L.tileLayer('https://tile.opentopomap.org/{z}/{x}/{y}.png', {
            maxZoom: 19,
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://opentopomap.org">OpenTopoMap</a>',
        }).addTo(map);

        let marker = null;
        const placeMarker = (lat, lng) => {
            if (lat == null || lng == null) return;
            if (marker) {
                marker.setLatLng([lat, lng]);
            } else {
                marker = L.marker([lat, lng]).addTo(map);
            }
        };

        if (hasStart) {
            placeMarker(startLat, startLng);
        }

        map.on('click', (event) => {
            const { lat, lng } = event.latlng;
            if (latInput) latInput.value = lat.toFixed(6);
            if (lngInput) lngInput.value = lng.toFixed(6);
            placeMarker(lat, lng);
        });

        [latInput, lngInput].forEach((input) => {
            if (!input) return;
            input.addEventListener('change', () => {
                const lat = toNumber(latInput ? latInput.value : null);
                const lng = toNumber(lngInput ? lngInput.value : null);
                if (lat == null || lng == null) return;
                placeMarker(lat, lng);
                map.setView([lat, lng], Math.max(map.getZoom(), 14));
            });
        });
    }

    // Initialize Leaflet map on ServiceRequest detail page.
    const detailMapEl = document.getElementById('request-map');
    const detailDataEl = document.getElementById('request-coords-data');
    if (detailMapEl && detailDataEl && typeof L !== 'undefined') {
        const data = JSON.parse(detailDataEl.textContent);
        if (data && data.latitude != null && data.longitude != null) {
            const map = L.map(detailMapEl).setView([data.latitude, data.longitude], 14);
            L.tileLayer('https://tile.opentopomap.org/{z}/{x}/{y}.png', {
                maxZoom: 19,
                attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://opentopomap.org">OpenTopoMap</a>',
            }).addTo(map);
            L.marker([data.latitude, data.longitude])
                .addTo(map)
                .bindPopup(`<strong>${escapeHtml(data.title)}</strong><br>${escapeHtml(data.location_text)}`)
                .openPopup();
        }
    }

    // Login password visibility toggle.
    document.querySelectorAll('.auth-password-toggle').forEach((button) => {
        button.addEventListener('click', () => {
            const wrapper = button.closest('.auth-input-wrap-password');
            const input = wrapper ? wrapper.querySelector('input') : null;
            if (!input) return;

            const isPassword = input.type === 'password';
            input.type = isPassword ? 'text' : 'password';
            button.classList.toggle('is-visible', isPassword);
            button.setAttribute('aria-pressed', isPassword ? 'true' : 'false');
            button.setAttribute('aria-label', isPassword ? 'Hide password' : 'Show password');
        });
    });

    // Handyman dashboard greeting and mobile sidebar toggle.
    const greetingPrefix = document.getElementById('hm-greeting-prefix');
    if (greetingPrefix) {
        const hour = new Date().getHours();
        if (hour < 12) {
            greetingPrefix.textContent = 'Good morning';
        } else if (hour < 17) {
            greetingPrefix.textContent = 'Good afternoon';
        } else {
            greetingPrefix.textContent = 'Good evening';
        }
    }

    const hmMenuToggle = document.getElementById('hm-menu-toggle');
    const hmSidebar = document.getElementById('hm-sidebar');
    if (hmMenuToggle && hmSidebar) {
        const setSidebarOpen = (open) => {
            hmSidebar.classList.toggle('is-open', open);
            hmMenuToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
        };
        hmMenuToggle.addEventListener('click', () => {
            setSidebarOpen(!hmSidebar.classList.contains('is-open'));
        });
        document.addEventListener('click', (event) => {
            if (
                hmSidebar.classList.contains('is-open') &&
                !event.target.closest('#hm-sidebar') &&
                !event.target.closest('#hm-menu-toggle')
            ) {
                setSidebarOpen(false);
            }
        });
        hmSidebar.querySelectorAll('a').forEach((link) => {
            link.addEventListener('click', () => setSidebarOpen(false));
        });
    }

    // Dashboard notification bell dropdown.
    document.querySelectorAll('[data-notif]').forEach((root) => {
        const toggle = root.querySelector('[data-notif-toggle]');
        const panel = root.querySelector('[data-notif-panel]');
        if (!toggle || !panel) {
            return;
        }

        const setNotifOpen = (open) => {
            panel.hidden = !open;
            toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
        };

        toggle.addEventListener('click', (event) => {
            event.stopPropagation();
            setNotifOpen(panel.hidden);
        });

        document.addEventListener('click', (event) => {
            if (!panel.hidden && !root.contains(event.target)) {
                setNotifOpen(false);
            }
        });

        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && !panel.hidden) {
                setNotifOpen(false);
                toggle.focus();
            }
        });
    });

    // Handyman profile inline edit panel and documents View All toggle.
    const editPanel = document.getElementById('profile-edit-panel');
    if (editPanel) {
        const editButtons = document.querySelectorAll('[data-toggle-profile-edit]');
        editButtons.forEach((btn) => {
            btn.addEventListener('click', () => {
                const isHidden = editPanel.hasAttribute('hidden');
                if (isHidden) {
                    editPanel.removeAttribute('hidden');
                    editPanel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                } else {
                    editPanel.setAttribute('hidden', '');
                }
                editButtons.forEach((b) => {
                    if (b.hasAttribute('aria-expanded')) {
                        b.setAttribute('aria-expanded', isHidden ? 'true' : 'false');
                    }
                });
            });
        });
    }

    const docsToggle = document.getElementById('hp-docs-toggle');
    if (docsToggle) {
        docsToggle.addEventListener('click', () => {
            const extras = document.querySelectorAll('.hp-doc-extra');
            const showingAll = docsToggle.getAttribute('data-expanded') === 'true';
            extras.forEach((el) => {
                if (showingAll) {
                    el.setAttribute('hidden', '');
                } else {
                    el.removeAttribute('hidden');
                }
            });
            docsToggle.setAttribute('data-expanded', showingAll ? 'false' : 'true');
            docsToggle.textContent = showingAll ? 'View All' : 'Show Less';
        });
    }

    // Customer Post a Request: character counter, preferred time pills, and photo preview.
    const crDesc = document.querySelector('.cr-textarea-wrap textarea');
    const crCharCount = document.getElementById('cr-char-count');
    if (crDesc && crCharCount) {
        const updateCount = () => {
            crCharCount.textContent = `${crDesc.value.length}/500`;
        };
        updateCount();
        crDesc.addEventListener('input', updateCount);
    }

    const crTimeInput = document.getElementById('cr-preferred-time');
    document.querySelectorAll('.cr-time-pill').forEach((pill) => {
        pill.addEventListener('click', () => {
            document.querySelectorAll('.cr-time-pill').forEach((p) => p.classList.remove('is-active'));
            pill.classList.add('is-active');
            if (crTimeInput) {
                crTimeInput.value = pill.getAttribute('data-time-value') || 'Anytime';
            }
        });
    });

    const crMediaInput = document.getElementById('cr-media-input');
    const crMediaSlots = document.getElementById('cr-media-slots');
    if (crMediaInput && crMediaSlots) {
        crMediaInput.addEventListener('change', () => {
            const slots = crMediaSlots.querySelectorAll('.cr-media-slot');
            const files = Array.from(crMediaInput.files || []).slice(0, slots.length);
            slots.forEach((slot, index) => {
                const file = files[index];
                if (!file) return;
                if (file.type.startsWith('image/')) {
                    const reader = new FileReader();
                    reader.onload = (e) => {
                        slot.innerHTML = `<img src="${e.target.result}" alt="Selected issue media">`;
                    };
                    reader.readAsDataURL(file);
                } else if (file.type.startsWith('video/')) {
                    const reader = new FileReader();
                    reader.onload = (e) => {
                        slot.innerHTML = `<video src="${e.target.result}" muted playsinline alt="Selected issue media"></video>`;
                    };
                    reader.readAsDataURL(file);
                } else {
                    slot.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"></rect><circle cx="8.5" cy="8.5" r="1.5"></circle><polyline points="21 15 16 10 5 21"></polyline></svg>`;
                }
            });
        });
    }

    // Customer Profile: inline edit toggle & Change Password notice.
    const cpEditPanel = document.getElementById('cp-edit-panel');
    if (cpEditPanel) {
        const cpButtons = document.querySelectorAll('[data-toggle-customer-edit]');
        cpButtons.forEach((btn) => {
            btn.addEventListener('click', () => {
                const isHidden = cpEditPanel.hasAttribute('hidden');
                if (isHidden) {
                    cpEditPanel.removeAttribute('hidden');
                    cpEditPanel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                } else {
                    cpEditPanel.setAttribute('hidden', '');
                }
                cpButtons.forEach((b) => {
                    if (b.hasAttribute('aria-expanded')) {
                        b.setAttribute('aria-expanded', isHidden ? 'true' : 'false');
                    }
                });
            });
        });
    }

    const cpPasswordBtn = document.getElementById('cp-password-btn');
    const cpPasswordNote = document.getElementById('cp-password-note');
    if (cpPasswordBtn && cpPasswordNote) {
        cpPasswordBtn.addEventListener('click', () => {
            cpPasswordNote.hidden = !cpPasswordNote.hidden;
        });
    }
});
