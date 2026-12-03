document.addEventListener('DOMContentLoaded',()=>{
  document.querySelectorAll('.flash-close').forEach(button=>button.addEventListener('click',()=>button.parentElement.remove()));
});
