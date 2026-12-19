/* Hiệu ứng mùa lễ trên dải chào mừng: tuyết, cánh mai/đào, pháo hoa, sao, đèn lồng, hoa.
   Nhẹ (vài chục hạt), dừng khi tab ẩn, tắt hẳn khi người dùng chọn giảm chuyển động. */
(function () {
  "use strict";
  var body = document.body;
  var effect = body.getAttribute("data-effect");
  if (!effect || body.getAttribute("data-effects") !== "1") return;
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var canvases = Array.prototype.slice.call(document.querySelectorAll("[data-season-canvas]"));
  if (!canvases.length) return;

  var css = getComputedStyle(body);
  var C1 = css.getPropertyValue("--deco").trim() || "#ffd23f";
  var C2 = css.getPropertyValue("--deco-2").trim() || "#ffffff";

  function rand(a, b) { return a + Math.random() * (b - a); }

  function star(ctx, r) {
    ctx.beginPath();
    for (var i = 0; i < 10; i++) {
      var a = -Math.PI / 2 + i * Math.PI / 5, rr = i % 2 ? r * 0.4 : r;
      ctx.lineTo(Math.cos(a) * rr, Math.sin(a) * rr);
    }
    ctx.closePath(); ctx.fill();
  }
  function petals(ctx, r, n, color) {
    ctx.fillStyle = color;
    for (var i = 0; i < n; i++) {
      ctx.save(); ctx.rotate(i * Math.PI * 2 / n);
      ctx.beginPath(); ctx.ellipse(0, -r * 0.55, r * 0.38, r * 0.55, 0, 0, Math.PI * 2); ctx.fill();
      ctx.restore();
    }
  }

  function Scene(canvas) {
    var ctx = canvas.getContext("2d"), W = 0, H = 0, parts = [], sparks = [], dpr = Math.min(window.devicePixelRatio || 1, 2);
    function resize() {
      var r = canvas.getBoundingClientRect();
      W = r.width; H = r.height;
      canvas.width = W * dpr; canvas.height = H * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    resize();
    window.addEventListener("resize", resize);
    var count = { snow: 70, petals: 26, stars: 22, lanterns: 7, flowers: 20, fireworks: 0 }[effect] || 20;
    function spawn(initial) {
      var p = { x: rand(0, W), y: initial ? rand(0, H) : rand(-40, -10), s: rand(0.6, 1.3), rot: rand(0, 6.28),
                vr: rand(-0.02, 0.02), sway: rand(0, 6.28), c: Math.random() < 0.6 ? C1 : C2 };
      if (effect === "snow") { p.r = rand(1.2, 3.2); p.vy = rand(0.35, 0.9); p.c = "rgba(255,255,255," + rand(0.5, 0.95).toFixed(2) + ")"; }
      else if (effect === "lanterns") { p.y = initial ? rand(0, H) : H + 30; p.vy = -rand(0.18, 0.4); p.r = rand(7, 12); }
      else if (effect === "stars") { p.r = rand(2.5, 6); p.vy = rand(0.1, 0.3); p.tw = rand(0, 6.28); }
      else { p.r = rand(5, 9); p.vy = rand(0.4, 0.9); }
      return p;
    }
    for (var i = 0; i < count; i++) parts.push(spawn(true));

    function burst() {
      var x = rand(W * 0.15, W * 0.85), y = rand(H * 0.15, H * 0.55), c = Math.random() < 0.5 ? C1 : C2;
      for (var k = 0; k < 36; k++) {
        var a = k / 36 * Math.PI * 2, sp = rand(1.2, 2.6);
        sparks.push({ x: x, y: y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, life: 1, c: c });
      }
    }
    var lastBurst = 0;

    function frame(t) {
      ctx.clearRect(0, 0, W, H);
      if (effect === "fireworks") {
        if (t - lastBurst > 1100) { burst(); lastBurst = t; }
        for (var j = sparks.length - 1; j >= 0; j--) {
          var s = sparks[j];
          s.x += s.vx; s.y += s.vy; s.vy += 0.025; s.vx *= 0.985; s.life -= 0.012;
          if (s.life <= 0) { sparks.splice(j, 1); continue; }
          ctx.globalAlpha = Math.max(0, s.life); ctx.fillStyle = s.c;
          ctx.beginPath(); ctx.arc(s.x, s.y, 1.8, 0, 6.28); ctx.fill();
        }
        ctx.globalAlpha = 1;
        return;
      }
      parts.forEach(function (p, idx) {
        p.y += p.vy; p.sway += 0.015; p.rot += p.vr;
        var x = p.x + Math.sin(p.sway) * (effect === "snow" ? 0.6 : 1.2) * 12;
        if (p.y > H + 30 || p.y < -50) { parts[idx] = spawn(false); return; }
        ctx.save(); ctx.translate(x, p.y); ctx.rotate(p.rot);
        if (effect === "snow") {
          ctx.fillStyle = p.c; ctx.beginPath(); ctx.arc(0, 0, p.r, 0, 6.28); ctx.fill();
        } else if (effect === "petals") {
          petals(ctx, p.r * p.s * 1.4, 5, p.c === C1 ? C1 : C2);
          ctx.fillStyle = "#e07a12"; ctx.beginPath(); ctx.arc(0, 0, p.r * 0.22, 0, 6.28); ctx.fill();
        } else if (effect === "flowers") {
          petals(ctx, p.r * p.s * 1.2, 6, p.c);
        } else if (effect === "stars") {
          p.tw += 0.05; ctx.globalAlpha = 0.55 + Math.sin(p.tw) * 0.35; ctx.fillStyle = C1; star(ctx, p.r);
        } else if (effect === "lanterns") {
          ctx.rotate(-p.rot + Math.sin(p.sway) * 0.15);
          ctx.shadowColor = C1; ctx.shadowBlur = 14; ctx.fillStyle = C1;
          ctx.beginPath(); ctx.ellipse(0, 0, p.r * 0.8, p.r, 0, 0, 6.28); ctx.fill();
          ctx.shadowBlur = 0; ctx.fillStyle = "rgba(255,243,196,.9)";
          ctx.beginPath(); ctx.ellipse(0, 0, p.r * 0.35, p.r * 0.55, 0, 0, 6.28); ctx.fill();
        }
        ctx.restore();
      });
    }
    return { frame: frame, clear: function () { ctx.clearRect(0, 0, W, H); } };
  }

  var scenes = canvases.map(Scene);
  if (reduce) { scenes.forEach(function (s) { s.frame(0); }); return; }   // vẽ 1 khung tĩnh
  var running = true, raf = null;
  function loop(t) {
    if (!running) return;
    if (!body.classList.contains("effects-off")) scenes.forEach(function (s) { s.frame(t); });
    raf = requestAnimationFrame(loop);
  }
  document.addEventListener("visibilitychange", function () {
    running = !document.hidden;
    if (running) raf = requestAnimationFrame(loop); else if (raf) cancelAnimationFrame(raf);
  });
  document.addEventListener("qlsv:effects", function (e) { if (e.detail.off) scenes.forEach(function (s) { s.clear(); }); });
  raf = requestAnimationFrame(loop);
})();
