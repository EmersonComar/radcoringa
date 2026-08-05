document.addEventListener('DOMContentLoaded', function () {
  var menuBtn = document.querySelector('[data-md-nav-toggle]');
  var nav = document.getElementById('md-top-app-bar-nav');
  if (menuBtn && nav) {
    menuBtn.addEventListener('click', function () {
      var isOpen = nav.classList.toggle('is-open');
      menuBtn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    });
  }

  document.querySelectorAll('[data-md-dismiss]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var banner = btn.closest('.md-banner');
      if (banner) {
        banner.classList.add('is-dismissed');
      }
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
      var input = row.querySelector('.md-field__input');
      var hasValue = input && input.value.trim() !== '';
      var hasError = row.querySelector('.md-field__supporting') !== null;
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
          var ipInput = row.querySelector('.md-field__input');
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
