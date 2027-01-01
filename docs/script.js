/* jt-live-whisper — GitHub Pages 共用腳本：語言切換 / 點圖放大 / 指令複製 */
(function(){
  // 中英雙語切換（記住偏好）
  var btn = document.getElementById('langBtn');
  var menu = document.getElementById('langMenu');
  var items = menu ? Array.prototype.slice.call(menu.querySelectorAll('[data-lang]')) : [];
  var KEY = 'jtlw-doc-lang';
  if (localStorage.getItem(KEY) === 'en') document.body.classList.add('lang-en');
  function curLang(){ return document.body.classList.contains('lang-en') ? 'en' : 'zh'; }
  function markLang(){
    items.forEach(function(b){ b.setAttribute('aria-checked', String(b.dataset.lang === curLang())); });
  }
  function openLang(v){
    menu.hidden = !v;
    btn.setAttribute('aria-expanded', String(v));
  }
  markLang();
  if (btn && menu){
    btn.addEventListener('click', function(){
      openLang(menu.hidden);
      if (!menu.hidden) items.filter(function(b){ return b.dataset.lang === curLang(); })[0].focus({preventScroll:true});
    });
    items.forEach(function(b){
      b.addEventListener('click', function(){
        document.body.classList.toggle('lang-en', b.dataset.lang === 'en');
        localStorage.setItem(KEY, b.dataset.lang);
        markLang(); openLang(false); btn.focus({preventScroll:true});
      });
    });
    // 點選單外面、按 Esc、用 Tab 離開都要關；上下鍵換項目
    document.addEventListener('click', function(e){
      if (!menu.hidden && !menu.parentNode.contains(e.target)) openLang(false);
    });
    menu.parentNode.addEventListener('focusout', function(e){
      if (e.relatedTarget && !menu.parentNode.contains(e.relatedTarget)) openLang(false);
    });
    menu.parentNode.addEventListener('keydown', function(e){
      if (menu.hidden) return;
      if (e.key === 'Escape'){ openLang(false); btn.focus({preventScroll:true}); }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp'){
        e.preventDefault();
        var i = items.indexOf(document.activeElement), d = e.key === 'ArrowDown' ? 1 : -1;
        items[(i + d + items.length) % items.length].focus();
      }
    });
  }

  // 點擊擷圖放大（lightbox）
  var lb = document.getElementById('lightbox');
  if (lb){
    var lbImg = document.getElementById('lightbox-img');
    document.querySelectorAll('.shot').forEach(function(img){
      img.addEventListener('click', function(){
        lbImg.src = img.getAttribute('src');
        lbImg.alt = img.getAttribute('alt') || '';
        lb.classList.add('on');
      });
    });
    var close = function(){ lb.classList.remove('on'); lbImg.src=''; };
    lb.addEventListener('click', close);
    document.addEventListener('keydown', function(e){ if (e.key === 'Escape') close(); });
  }

  // 指令區塊：複製按鈕（去掉註解只複製指令）
  var en = function(){ return document.body.classList.contains('lang-en'); };
  document.querySelectorAll('pre').forEach(function(pre){
    var b = document.createElement('button');
    b.type = 'button'; b.className = 'copy-btn';
    var label = function(){ b.textContent = en() ? 'Copy' : '複製'; };
    label();
    b.addEventListener('click', function(){
      var clone = pre.cloneNode(true);
      clone.querySelectorAll('.c, .copy-btn').forEach(function(n){ n.remove(); });
      var cmd = clone.textContent.replace(/\n{2,}/g, '\n').trim();
      navigator.clipboard.writeText(cmd).then(function(){
        b.textContent = en() ? 'Copied' : '已複製'; b.classList.add('ok');
        setTimeout(function(){ label(); b.classList.remove('ok'); }, 1500);
      });
    });
    pre.appendChild(b);
  });
})();

/* 首頁招牌標題輪播（每 5 秒換一句；減少動態效果時停在第一句） */
(function(){
  var items = document.querySelectorAll('.rot-item');
  if (items.length < 2) return;
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  var i = 0;
  setInterval(function(){
    if (document.hidden) return;
    items[i].classList.remove('on'); items[i].setAttribute('aria-hidden', 'true');
    i = (i + 1) % items.length;
    items[i].classList.add('on'); items[i].removeAttribute('aria-hidden');
  }, 5000);
})();
