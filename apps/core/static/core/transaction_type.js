document.querySelectorAll('[data-type-buttons]').forEach(control => {
  const select = control.querySelector('select');
  const group = control.querySelector('[role="radiogroup"]');
  group.hidden = false;
  select.hidden = true;
  const radios = group.querySelectorAll('input[type="radio"]');
  const required = select.required;
  select.required = false;
  radios.forEach(radio => { radio.required = required; });
  const update = () => radios.forEach(radio => radio.checked = radio.value === select.value);
  radios.forEach(radio => radio.addEventListener('change', () => {
    select.value = radio.value;
    select.dispatchEvent(new Event('change', {bubbles:true}));
  }));
  select.addEventListener('change', update);
  update();
});
