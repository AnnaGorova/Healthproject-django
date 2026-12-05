const recordDateField = document.querySelector('.record-date-control input[name="record_day"]');
const recordDatePicker = document.querySelector('.record-date-picker');

if (recordDateField && recordDatePicker) {
    const mobileDate = document.querySelector('.record-mobile-date');
    if (mobileDate) {
        const dateGroup = recordDateField.closest('.record-field');
        const wellbeingHeading = dateGroup.parentElement;
        const mobileLayout = window.matchMedia('(max-width: 600px)');
        recordDateField.setAttribute('form', 'health-record-form');

        const placeDate = () => {
            recordDatePicker.open = false;
            mobileDate.hidden = !mobileLayout.matches;
            const container = mobileLayout.matches ? mobileDate : wellbeingHeading;
            container.append(dateGroup);
        };
        placeDate();
        mobileLayout.addEventListener('change', placeDate);
    }

    const toggle = recordDatePicker.querySelector('summary');
    recordDatePicker.hidden = false;

    recordDatePicker.addEventListener('click', event => {
        const day = event.target.closest('button[data-day]:enabled');
        if (!day) return;
        recordDateField.value = day.dataset.day;
        recordDatePicker.open = false;
        recordDateField.focus();
    });
    recordDatePicker.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || !recordDatePicker.open) return;
        recordDatePicker.open = false;
        toggle.focus();
    });
    document.addEventListener('click', event => {
        if (!recordDatePicker.contains(event.target)) recordDatePicker.open = false;
    });
}
