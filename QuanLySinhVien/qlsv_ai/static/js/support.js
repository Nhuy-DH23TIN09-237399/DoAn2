/* Bóng chat trao đổi trực tiếp với Phòng đào tạo (polling, không phụ thuộc thư viện ngoài).
   Nội dung luôn được gắn bằng textContent nên không thể chèn mã HTML/JS qua tin nhắn. */
(function () {
  "use strict";

  function getJSON(url) {
    return fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
  }
  function postForm(url, form, data) {
    var fd = new FormData();
    Object.keys(data).forEach(function (k) { if (data[k] != null) fd.append(k, data[k]); });
    fd.append("csrf_token", form.querySelector("[name=csrf_token]").value);
    return fetch(url, { method: "POST", body: fd, credentials: "same-origin" })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { return { ok: r.ok, data: j }; }); });
  }
  function setCount(el, n) {
    if (!el) return;
    el.textContent = n ? String(n) : "";
    el.hidden = !n;
  }

  function Chat(root, opts) {
    var log = root.querySelector("[data-support-log]");
    var form = root.querySelector("[data-support-form]");
    var input = form.querySelector("textarea");
    var button = form.querySelector("button[type=submit]");
    var last = +(root.getAttribute("data-last") || 0);

    function bottom() { log.scrollTop = log.scrollHeight; }
    function render(m) {
      var d = document.createElement("div");
      d.className = "sup-msg " + (m.auto ? "auto" : (m.mine ? "mine" : "theirs"));
      d.setAttribute("data-id", m.id);
      var p = document.createElement("p"); p.textContent = m.body; d.appendChild(p);
      var meta = document.createElement("span"); meta.className = "sup-meta"; meta.textContent = m.who + ", " + m.when;
      d.appendChild(meta);
      log.appendChild(d);
    }
    function add(list) {
      var added = false;
      (list || []).forEach(function (m) { if (m.id > last) { render(m); last = m.id; added = true; } });
      if (added) bottom();
      return added;
    }
    function seen(flag) {
      var old = log.querySelector(".sup-seen");
      if (old) old.remove();
      var mine = log.querySelectorAll(".sup-msg.mine");
      if (!flag || !mine.length) return;
      var s = document.createElement("span"); s.className = "sup-seen"; s.textContent = "Đã xem";
      mine[mine.length - 1].appendChild(s);
    }
    function error(text) {
      var e = root.querySelector(".sup-error");
      if (!text) { if (e) e.remove(); return; }
      if (!e) { e = document.createElement("div"); e.className = "sup-error"; form.parentNode.insertBefore(e, form); }
      e.textContent = text;
    }
    function refresh(markRead) {
      return getJSON(opts.url + "?after=" + last + (markRead ? "&read=1" : "")).then(function (res) {
        add(res.messages); seen(res.seen);
        if (opts.onData) opts.onData(res, log.querySelectorAll(".sup-msg").length);
        return res;
      });
    }
    function send() {
      var text = input.value.trim();
      if (!text) return;
      button.disabled = true;
      postForm(opts.sendUrl, form, Object.assign({ message: text }, opts.extra ? opts.extra() : {}))
        .then(function (r) {
          if (!r.ok) { error(r.data.error || "Không gửi được tin nhắn, thử lại sau."); return; }
          error(""); input.value = ""; autosize();
          if (opts.onSent) opts.onSent();
          return refresh(true);
        })
        .catch(function () { error("Mất kết nối. Kiểm tra mạng rồi gửi lại."); })
        .finally(function () { button.disabled = false; input.focus(); });
    }
    function autosize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 120) + "px"; }
    form.addEventListener("submit", function (e) { e.preventDefault(); send(); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    });
    input.addEventListener("input", autosize);
    bottom();
    return { refresh: refresh, input: input, log: log, bottom: bottom };
  }

  /* ---------- Sinh viên: bóng chat nổi ---------- */
  var stu = document.querySelector('[data-support="student"]');
  if (stu) {
    var fab = stu.querySelector(".support-fab");
    var panel = stu.querySelector(".support-panel");
    var badge = stu.querySelector("[data-support-badge]");
    var topics = stu.querySelector("[data-support-topics]");
    var url = stu.getAttribute("data-messages-url");
    var topic = null, open = false, loaded = false, timer = null;
    var chat = Chat(stu, {
      url: url, sendUrl: stu.getAttribute("data-send-url"),
      extra: function () { return topic ? { topic: topic } : {}; },
      onSent: function () { topic = null; },
      onData: function (res, count) {
        setCount(badge, open ? 0 : res.unread);
        topics.hidden = count > 0;
        if (!count && !chat.log.querySelector(".support-intro")) {
          var intro = document.createElement("p"); intro.className = "support-intro";
          intro.textContent = "Bạn cần hỗ trợ về điểm, lịch học, thủ tục học vụ hay tài khoản? Chọn chủ đề hoặc nhập câu hỏi, cán bộ Phòng đào tạo sẽ trả lời tại đây.";
          chat.log.appendChild(intro);
        } else if (count) {
          var i = chat.log.querySelector(".support-intro"); if (i) i.remove();
        }
      }
    });
    function schedule() { clearTimeout(timer); timer = setTimeout(tick, open ? 5000 : 30000); }
    function tick() {
      if (document.hidden) { schedule(); return; }
      var p = open || loaded ? chat.refresh(open)
        : getJSON(url + "?count=1").then(function (res) { setCount(badge, res.unread); });
      p.catch(function () {}).finally(schedule);
    }
    function toggle(force) {
      open = typeof force === "boolean" ? force : !open;
      panel.hidden = !open;
      fab.setAttribute("aria-expanded", String(open));
      try { sessionStorage.setItem("qlsv-support-open", open ? "1" : "0"); } catch (e) { /* bỏ qua */ }
      if (open) {
        loaded = true;
        chat.refresh(true).then(function () { setCount(badge, 0); chat.bottom(); }).catch(function () {});
        chat.input.focus();
      } else {
        fab.focus();
      }
      schedule();
    }
    fab.addEventListener("click", function () { toggle(); });
    stu.querySelector("[data-support-close]").addEventListener("click", function () { toggle(false); });
    panel.addEventListener("keydown", function (e) { if (e.key === "Escape") toggle(false); });
    topics.querySelectorAll("[data-topic]").forEach(function (b) {
      b.addEventListener("click", function () {
        topic = b.getAttribute("data-topic");
        chat.input.value = "Em cần hỏi về " + topic.toLowerCase() + ": ";
        chat.input.focus();
      });
    });
    var wasOpen = false;
    try { wasOpen = sessionStorage.getItem("qlsv-support-open") === "1"; } catch (e) { /* bỏ qua */ }
    if (wasOpen) toggle(true); else schedule();
  }

  /* ---------- Phòng đào tạo: một cuộc trao đổi trong hộp thư ---------- */
  var navCount = document.querySelector("[data-support-count]");
  var th = document.querySelector('[data-support="thread"]');
  if (th) {
    var tchat = Chat(th, {
      url: th.getAttribute("data-messages-url"), sendUrl: th.getAttribute("data-send-url"),
      onData: function (res) { setCount(navCount, res.unread); }
    });
    th.querySelectorAll("[data-canned]").forEach(function (b) {
      b.addEventListener("click", function () {
        tchat.input.value = b.getAttribute("data-canned"); tchat.input.focus();
      });
    });
    (function poll() {
      setTimeout(function () {
        (document.hidden ? Promise.resolve() : tchat.refresh(true)).catch(function () {}).finally(poll);
      }, 5000);
    })();
  }

  /* ---------- Phòng đào tạo: nút nổi báo tin nhắn mới ở các trang khác ---------- */
  var staff = document.querySelector('[data-support="staff"]');
  if (staff) {
    var sb = staff.querySelector("[data-support-badge]");
    (function poll() {
      setTimeout(function () {
        if (document.hidden) { poll(); return; }
        getJSON(staff.getAttribute("data-unread-url"))
          .then(function (res) { setCount(sb, res.unread); setCount(navCount, res.unread); })
          .catch(function () {}).finally(poll);
      }, 30000);
    })();
  }
})();
