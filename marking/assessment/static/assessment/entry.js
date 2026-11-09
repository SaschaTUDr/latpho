'use strict';

const entry = document.getElementById('mark-entry');
if (entry) {
    let dirty = entry.dataset.unsaved === 'true';
    let confirmed = false;
    const total = document.getElementById('mark-total');
    const dialog = document.getElementById('submit-dialog');
    const submitButton = document.getElementById('submit-assessment');
    const confirmation = document.getElementById('confirm-submission');
    const syncAbsence = () => {
        entry.querySelectorAll('.no-submission-input').forEach(checkbox => {
            const input = checkbox.closest('tr').querySelector('.mark-input');
            if (checkbox.checked && !input.disabled) {
                input.dataset.previousMark = input.value;
                input.value = '';
            } else if (!checkbox.checked && input.disabled) {
                input.value = input.dataset.previousMark || '';
                delete input.dataset.previousMark;
            }
            input.disabled = checkbox.checked;
        });
    };
    const updateTotal = () => {
        let hundredths = 0;
        let count = 0;
        entry.querySelectorAll('.mark-input').forEach(input => {
            if (input.disabled || input.value.trim() === '') return;
            const value = Number(input.value);
            if (Number.isFinite(value)) { hundredths += Math.round(value * 100); count += 1; }
        });
        total.textContent = count ? (hundredths / 100).toLocaleString('en-GB', {maximumFractionDigits: 2}) : '—';
    };
    entry.addEventListener('input', () => { dirty = true; syncAbsence(); updateTotal(); });
    entry.addEventListener('submit', event => {
        if (event.submitter === submitButton && !confirmed && typeof dialog.showModal === 'function') {
            event.preventDefault();
            dialog.showModal();
            return;
        }
        dirty = false;
    });
    document.getElementById('cancel-submission').addEventListener('click', () => { dialog.close(); });
    document.getElementById('confirm-submission-button').addEventListener('click', () => {
        confirmed = true;
        confirmation.value = 'yes';
        dialog.close();
        entry.requestSubmit(submitButton);
    });
    window.addEventListener('beforeunload', event => {
        if (dirty) { event.preventDefault(); event.returnValue = ''; }
    });
    syncAbsence();
    updateTotal();
}
