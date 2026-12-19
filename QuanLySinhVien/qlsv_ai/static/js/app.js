/* QLSV-AI: tương tác phía trình duyệt (không phụ thuộc thư viện ngoài) */
(function () {
  "use strict";
  var body = document.body;

  function store(key, val) {
    try { if (val === undefined) return localStorage.getItem(key); localStorage.setItem(key, val); }
    catch (e) { return null; }
  }

  /* ---------- Menu trên điện thoại ---------- */
  document.querySelectorAll("[data-toggle-nav]").forEach(function (b) {
    b.addEventListener("click", function () { body.classList.toggle("nav-open"); });
  });
  document.querySelectorAll("[data-close-nav]").forEach(function (b) {
    b.addEventListener("click", function () { body.classList.remove("nav-open"); });
  });

  /* ---------- Bật/tắt hiệu ứng mùa lễ (lưu theo trình duyệt) ---------- */
  if (store("qlsv-effects") === "off") body.classList.add("effects-off");
  document.querySelectorAll("[data-toggle-effects]").forEach(function (b) {
    b.addEventListener("click", function () {
      var off = body.classList.toggle("effects-off");
      store("qlsv-effects", off ? "off" : "on");
      document.dispatchEvent(new CustomEvent("qlsv:effects", { detail: { off: off } }));
    });
  });

  /* ---------- Chú thích khi rê chuột / focus ---------- */
  var tip = document.getElementById("tip");
  function showTip(el, x, y) {
    if (!tip) return;
    tip.textContent = el.getAttribute("data-tip");
    tip.classList.add("show");
    var r = tip.getBoundingClientRect();
    var left = Math.min(window.innerWidth - r.width - 8, Math.max(8, x - r.width / 2));
    var top = y - r.height - 12;
    if (top < 8) top = y + 18;
    tip.style.left = left + "px";
    tip.style.top = top + "px";
  }
  function hideTip() { if (tip) tip.classList.remove("show"); }
  document.addEventListener("mousemove", function (e) {
    var el = e.target.closest ? e.target.closest("[data-tip]") : null;
    if (el) showTip(el, e.clientX, e.clientY); else hideTip();
  });
  document.addEventListener("focusin", function (e) {
    var el = e.target.closest ? e.target.closest("[data-tip]") : null;
    if (el) { var r = el.getBoundingClientRect(); showTip(el, r.left + r.width / 2, r.top); }
  });
  document.addEventListener("focusout", hideTip);
  document.addEventListener("scroll", hideTip, true);

  /* ---------- Xác nhận thao tác nguy hiểm ---------- */
  document.querySelectorAll("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      if (!window.confirm(f.getAttribute("data-confirm"))) e.preventDefault();
    });
  });
  // Điểm danh: đưa buổi đang chọn vào giữa dải buổi học
  var activeSession = document.querySelector(".session-strip a.active");
  if (activeSession) {
    var strip = activeSession.parentElement;
    strip.scrollLeft = activeSession.offsetLeft - strip.offsetLeft - strip.clientWidth / 2 + activeSession.clientWidth / 2;
  }
  // Điểm danh: đặt tất cả về "có mặt"
  document.querySelectorAll("[data-all-present]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      btn.closest("form").querySelectorAll('input[type="radio"][value="present"]').forEach(function (r) { r.checked = true; });
    });
  });

  document.querySelectorAll("[data-autosubmit]").forEach(function (el) {
    el.addEventListener("change", function () { el.form.submit(); });
  });
  /* ---------- Form xử lý buổi dạy: hiện phần theo cách xử lý, tải lại khi đổi ngày ---------- */
  var kindRadios = document.querySelectorAll("input[name=kind]");
  if (kindRadios.length) {
    var syncKind = function () {
      var checked = document.querySelector("input[name=kind]:checked");
      var k = checked ? checked.value : "";
      document.querySelectorAll("[data-kind]").forEach(function (el) {
        el.hidden = el.getAttribute("data-kind") !== k;
      });
    };
    kindRadios.forEach(function (r) { r.addEventListener("change", syncKind); });
    syncKind();
  }
  document.querySelectorAll("select[data-reload]").forEach(function (sel) {
    sel.addEventListener("change", function () {
      var f = sel.form, params = new URLSearchParams();
      ["schedule_id", "next"].forEach(function (n) {
        var el = f.querySelector("[name=" + n + "]");
        if (el && el.value) params.set(n, el.value);
      });
      params.set("date", sel.value);
      window.location = window.location.pathname + "?" + params.toString();
    });
  });

  document.querySelectorAll("[data-print]").forEach(function (b) {
    b.addEventListener("click", function () { window.print(); });
  });

  /* ---------- Quy đổi điểm (giống core/grading.py) ---------- */
  var SCALE = [[8.5, "A", 4], [8.0, "B+", 3.5], [7.0, "B", 3], [6.5, "C+", 2.5], [5.5, "C", 2], [5.0, "D+", 1.5], [4.0, "D", 1]];
  function toLetter(t) {
    for (var i = 0; i < SCALE.length; i++) if (t >= SCALE[i][0] - 1e-9) return [SCALE[i][1], SCALE[i][2]];
    return ["F", 0];
  }
  function letterHtml(l) {
    var span = document.createElement("span");
    span.className = "letter " + l.replace("+", "p");
    span.textContent = l;
    return span;
  }
  function num(v) {
    if (v === null || v === undefined) return null;
    v = String(v).trim().replace(",", ".");
    if (v === "") return null;
    var n = Number(v);
    return isNaN(n) ? NaN : n;
  }

  /* ---------- Bảng nhập điểm: tự tính tổng kết, đánh dấu ô đã sửa ---------- */
  var sheet = document.querySelector("[data-gradesheet]");
  if (sheet) {
    var w = { att: +sheet.dataset.wAtt, mid: +sheet.dataset.wMid, fin: +sheet.dataset.wFin };
    var dirty = false;
    sheet.querySelectorAll("tr[data-row]").forEach(function (tr) {
      var inputs = tr.querySelectorAll(".grade-input");
      function recalc() {
        var vals = {}, ok = true;
        inputs.forEach(function (inp) {
          var v = num(inp.value);
          var bad = v !== null && (isNaN(v) || v < 0 || v > 10);
          inp.classList.toggle("bad", bad);
          inp.classList.toggle("dirty", inp.value !== inp.defaultValue);
          if (bad) ok = false;
          vals[inp.dataset.col] = v;
        });
        var cell = tr.querySelector("[data-total]"), lc = tr.querySelector("[data-letter]");
        if (ok && vals.att !== null && vals.mid !== null && vals.fin !== null) {
          var t = Math.round((vals.att * w.att + vals.mid * w.mid + vals.fin * w.fin) * 100) / 100;
          cell.textContent = t.toFixed(2);
          lc.innerHTML = ""; lc.appendChild(letterHtml(toLetter(t)[0]));
        } else {
          cell.textContent = "—"; lc.textContent = "";
        }
      }
      inputs.forEach(function (inp) {
        inp.addEventListener("input", function () { dirty = true; recalc(); });
      });
    });
    var form = sheet.closest("form");
    if (form) form.addEventListener("submit", function () { dirty = false; });
    window.addEventListener("beforeunload", function (e) { if (dirty) { e.preventDefault(); e.returnValue = ""; } });
  }

  /* ---------- Mô phỏng "nếu... thì" trên trang dự báo ---------- */
  var blocks = document.querySelectorAll("[data-whatif]");
  if (blocks.length) {
    var ww = JSON.parse(document.getElementById("weights").textContent);
    var base = JSON.parse(document.getElementById("gpa-base").textContent);
    function update() {
      var pts = base.points, cr = base.credits;
      blocks.forEach(function (b) {
        var att = num(b.dataset.att), mid = num(b.dataset.mid);
        var r = b.querySelector("input[type=range]");
        var v = +r.value;
        var a = att === null ? v : att, m = mid === null ? v : mid;
        var t = Math.round((a * ww.att + m * ww.mid + v * ww.fin) * 100) / 100;
        var lg = toLetter(t);
        pts += lg[1] * (+b.dataset.credits); cr += (+b.dataset.credits);
        b.querySelector("[data-val]").textContent = v.toFixed(1);
        var out = b.querySelector("[data-out]");
        out.textContent = "";
        out.appendChild(document.createTextNode("Tổng kết " + t.toFixed(2) + " "));
        out.appendChild(letterHtml(lg[0]));
        out.appendChild(document.createTextNode(t >= 4 ? "  qua môn" : "  chưa qua môn"));
      });
      var g = document.getElementById("whatif-gpa");
      if (g) g.textContent = cr ? (pts / cr).toFixed(2) : "—";
    }
    blocks.forEach(function (b) { b.querySelector("input[type=range]").addEventListener("input", update); });
    update();
  }

  /* ---------- Trợ lý AI (chat) ---------- */
  var chatForm = document.getElementById("chat-form");
  if (chatForm) {
    var log = document.getElementById("chat-log");
    var input = chatForm.querySelector("textarea");
    var btn = chatForm.querySelector("button[type=submit]");
    var SRC = { claude: "Claude, dựa trên dữ liệu của bạn", rule: "Trả lời tự động theo dữ liệu (không dùng AI tạo sinh)",
                refusal: "Ngoài phạm vi trợ lý học tập", limit: "Giới hạn sử dụng" };

    function renderText(el, text) {
      var lines = String(text).split(/\n/), ul = null;
      lines.forEach(function (line) {
        var m = line.match(/^\s*[-•*]\s+(.*)$/);
        if (m) {
          if (!ul) { ul = document.createElement("ul"); el.appendChild(ul); }
          var li = document.createElement("li"); li.textContent = m[1].replace(/\*\*/g, ""); ul.appendChild(li);
        } else if (line.trim()) {
          ul = null;
          var p = document.createElement("p"); p.textContent = line.replace(/\*\*/g, ""); el.appendChild(p);
        }
      });
    }
    function add(sender, text, source) {
      var d = document.createElement("div");
      d.className = "msg " + sender + (source === "refusal" || source === "limit" ? " refusal" : "");
      if (sender === "user") d.textContent = text;
      else {
        renderText(d, text);
        if (source) {
          var meta = document.createElement("div"); meta.className = "meta";
          var tag = document.createElement("span"); tag.className = "source-tag"; tag.textContent = SRC[source] || source;
          meta.appendChild(tag); d.appendChild(meta);
        }
      }
      log.appendChild(d);
      log.scrollTop = log.scrollHeight;
      return d;
    }
    log.querySelectorAll("[data-render]").forEach(function (el) {
      var t = el.getAttribute("data-render"); el.removeAttribute("data-render");
      var meta = el.querySelector(".meta");
      if (meta) el.removeChild(meta);
      renderText(el, t);
      if (meta) el.appendChild(meta);
    });
    log.scrollTop = log.scrollHeight;

    function send(text) {
      text = (text || "").trim();
      if (!text) return;
      add("user", text);
      input.value = ""; btn.disabled = true;
      var wait = document.createElement("div"); wait.className = "typing"; wait.textContent = "Trợ lý đang trả lời…";
      log.appendChild(wait); log.scrollTop = log.scrollHeight;
      var fd = new FormData(); fd.append("message", text);
      fd.append("csrf_token", chatForm.querySelector("[name=csrf_token]").value);
      fetch(chatForm.action, { method: "POST", body: fd, credentials: "same-origin" })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (res) { wait.remove(); add("assistant", res.reply, res.source); })
        .catch(function () { wait.remove(); add("assistant", "Không gửi được câu hỏi. Kiểm tra kết nối rồi thử lại.", "limit"); })
        .finally(function () { btn.disabled = false; input.focus(); });
    }
    chatForm.addEventListener("submit", function (e) { e.preventDefault(); send(input.value); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input.value); }
    });
    document.querySelectorAll("[data-suggest]").forEach(function (b) {
      b.addEventListener("click", function () { send(b.textContent); });
    });
  }
})();
