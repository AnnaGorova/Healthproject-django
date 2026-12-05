const doctorsPage = document.querySelector('.doctors-page');
const doctorsSearchForm = doctorsPage.querySelector('.doctors-search');
const doctorsSearchInput = doctorsSearchForm.elements.q;
const doctorsResults = doctorsPage.querySelector('.doctors-list');
const doctorsSpecialties = doctorsPage.querySelector('.doctors-specialty-filters');
const doctorsSearchStatus = doctorsPage.querySelector('.doctors-search-status');
const doctorsMobileLayout = window.matchMedia('(max-width: 700px)');
let doctorsSearchTimer;
let doctorsSearchRequest;

function fitDoctorSpecialties() {
    const more = doctorsSpecialties.querySelector('.doctors-more-specialties');
    const options = more.querySelector('.doctors-more-options');
    more.before(...options.children);
    const links = [...doctorsSpecialties.querySelectorAll(':scope > a')];
    const gap = parseFloat(getComputedStyle(doctorsSpecialties).columnGap);
    const availableWidth = doctorsSpecialties.clientWidth;
    const widths = links.map(link => link.getBoundingClientRect().width);
    const totalWidth = widths.reduce((total, width) => total + width, 0) + gap * (links.length - 1);

    const mobileVisibleLimit = 3; // «Усі» and two specialties.
    more.hidden = totalWidth <= availableWidth && (!doctorsMobileLayout.matches || links.length <= mobileVisibleLimit);
    if (more.hidden) {
        more.open = false;
        return;
    }

    let occupied = more.getBoundingClientRect().width + widths[0];
    let visible = 1;
    while (visible < links.length && occupied + widths[visible] + 2 * gap <= availableWidth) {
        occupied += widths[visible] + gap;
        visible++;
    }
    if (doctorsMobileLayout.matches) visible = mobileVisibleLimit;
    const overflow = links.slice(visible);
    more.hidden = overflow.length === 0;
    if (more.hidden) more.open = false;
    options.append(...overflow);
}

async function updateDoctorResults() {
    const request = new AbortController();
    doctorsSearchRequest = request;
    const url = new URL(doctorsSearchForm.action);
    const filters = new URLSearchParams(new FormData(doctorsSearchForm));
    const query = doctorsSearchInput.value.trim();
    if (query) filters.set('q', query);
    else filters.delete('q');
    url.search = filters;

    try {
        const response = await fetch(url, { signal: request.signal });
        if (!response.ok) throw new Error('Doctor search failed');
        const page = new DOMParser().parseFromString(await response.text(), 'text/html');
        if (request.signal.aborted) return;
        const results = page.querySelector('.doctors-list');
        const specialties = page.querySelector('.doctors-specialty-filters');
        if (!results || !specialties) throw new Error('Doctor results missing');
        doctorsResults.replaceChildren(...results.children);
        doctorsSpecialties.replaceChildren(...specialties.children);
        fitDoctorSpecialties();
        history.replaceState(history.state, '', url);
    } catch (error) {
        if (!request.signal.aborted) {
            doctorsSearchStatus.textContent = 'Не вдалося оновити список. Натисніть «Знайти», щоб повторити пошук.';
        }
    } finally {
        if (doctorsSearchRequest === request) doctorsResults.removeAttribute('aria-busy');
    }
}

function queueDoctorSearch(event) {
    clearTimeout(doctorsSearchTimer);
    doctorsSearchRequest?.abort();
    doctorsSearchRequest = null;
    doctorsResults.removeAttribute('aria-busy');
    doctorsSearchStatus.textContent = '';
    if (event.isComposing) return;
    doctorsResults.setAttribute('aria-busy', 'true');
    doctorsSearchTimer = setTimeout(updateDoctorResults, 250);
}

doctorsSearchInput.addEventListener('input', queueDoctorSearch);
doctorsSearchInput.addEventListener('compositionend', queueDoctorSearch);
fitDoctorSpecialties();
new ResizeObserver(fitDoctorSpecialties).observe(doctorsSpecialties);
doctorsMobileLayout.addEventListener('change', fitDoctorSpecialties);
document.fonts.ready.then(fitDoctorSpecialties);
