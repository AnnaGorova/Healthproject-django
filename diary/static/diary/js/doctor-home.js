document.querySelectorAll('[data-doctor-home-dialog]').forEach(trigger => {
    const dialog = document.getElementById(trigger.dataset.doctorHomeDialog);
    if (!dialog || typeof dialog.showModal !== 'function') return;

    trigger.addEventListener('click', event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        dialog.showModal();
    });

    dialog.addEventListener('click', event => {
        if (event.target !== dialog) return;
        const bounds = dialog.getBoundingClientRect();
        if (event.clientX < bounds.left || event.clientX > bounds.right ||
            event.clientY < bounds.top || event.clientY > bounds.bottom) {
            dialog.close();
        }
    });

});
