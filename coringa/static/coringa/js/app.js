document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('[data-ui-dismiss]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var banner = btn.closest('.ui-banner');
      if (banner) {
        banner.classList.add('is-dismissed');
      }
    });
  });

  document.querySelectorAll('[data-ui-copy]').forEach(function (btn) {
    var target = document.querySelector(btn.getAttribute('data-ui-copy'));
    var icon = btn.querySelector('.material-symbols-outlined');
    if (!target || !icon) { return; }
    var originalIcon = icon.textContent;

    var showCopiedFeedback = function () {
      icon.textContent = 'check';
      setTimeout(function () { icon.textContent = originalIcon; }, 1500);
    };

    btn.addEventListener('click', function () {
      var text = target.innerText.trim();
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(showCopiedFeedback);
        return;
      }
      var textarea = document.createElement('textarea');
      textarea.value = text;
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
      showCopiedFeedback();
    });
  });

  var ipFormsetContainer = document.getElementById('formset-container');
  var addIpBtn = document.getElementById('add-ip-btn');
  if (ipFormsetContainer && addIpBtn) {
    var MAX_IPS = 5;
    var ipRows = Array.prototype.slice.call(ipFormsetContainer.querySelectorAll('.ip-form'));
    var extraIpRows = ipRows.filter(function (row) {
      return row.getAttribute('data-has-instance') !== '1';
    });

    var isRowHidden = function (row) { return row.style.display === 'none'; };
    var visibleIpCount = function () {
      return ipRows.filter(function (row) { return !isRowHidden(row); }).length;
    };
    var updateAddIpButton = function () {
      var hasHiddenExtra = extraIpRows.some(isRowHidden);
      addIpBtn.style.display = (hasHiddenExtra && visibleIpCount() < MAX_IPS) ? '' : 'none';
    };
    var revealNextIpRow = function () {
      if (visibleIpCount() < MAX_IPS) {
        var hiddenExtras = extraIpRows.filter(isRowHidden);
        if (hiddenExtras.length) {
          hiddenExtras[0].style.display = '';
        }
      }
      updateAddIpButton();
    };

    extraIpRows.forEach(function (row) {
      var input = row.querySelector('.ui-field__input');
      var hasValue = input && input.value.trim() !== '';
      var hasError = row.querySelector('.ui-field__supporting') !== null;
      row.style.display = (hasValue || hasError) ? '' : 'none';
    });

    ipRows.forEach(function (row) {
      var removeBtn = row.querySelector('.ip-form-remove');
      if (!removeBtn) { return; }
      removeBtn.addEventListener('click', function () {
        if (row.getAttribute('data-has-instance') === '1') {
          var deleteInput = row.querySelector('input[name$="-DELETE"]');
          if (deleteInput) { deleteInput.checked = true; }
        } else {
          var ipInput = row.querySelector('.ui-field__input');
          if (ipInput) { ipInput.value = ''; }
        }
        row.style.display = 'none';
        updateAddIpButton();
      });
    });

    revealNextIpRow();
    addIpBtn.addEventListener('click', revealNextIpRow);
  }
});
