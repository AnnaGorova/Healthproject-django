const recordDateField = document.querySelector('.record-date-control input[name="record_day"]');
const mobileDate = document.querySelector('.record-mobile-date');

if (recordDateField && mobileDate) {
    const dateGroup = recordDateField.closest('.record-field');
    const wellbeingHeading = dateGroup.parentElement;
    const mobileLayout = window.matchMedia('(max-width: 600px)');
    recordDateField.setAttribute('form', 'health-record-form');

    const placeDate = () => {
        mobileDate.hidden = !mobileLayout.matches;
        const container = mobileLayout.matches ? mobileDate : wellbeingHeading;
        container.append(dateGroup);
    };
    placeDate();
    mobileLayout.addEventListener('change', placeDate);
}
