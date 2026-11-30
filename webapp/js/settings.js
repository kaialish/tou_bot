/**
 * ToU Mini App — Модуль настроек, тем и конфиденциальности
 */
window.TouApp = window.TouApp || {};

(function (app) {
  app.settings = app.settings || {};

  const getActiveUserId = () => app.tg?.initDataUnsafe?.user?.id || app.urlParams.get("user_id");

  // 1. Отрисовка текущего состояния настроек
  app.settings.renderSettings = function () {
    const s = app.state.data?.settings || {};
    const notifEnabled = s.notifications_enabled !== false;
    const mookEnabled = s.notify_mook === true;

    const tNotif = document.getElementById("toggleNotifications");
    const tNotifThumb = document.getElementById("toggleNotificationsThumb");
    const tMook = document.getElementById("toggleMook");
    const tMookThumb = document.getElementById("toggleMookThumb");
    const mookRow = document.getElementById("mookToggleRow");

    if (tNotif) {
      tNotif.className = `w-12 h-6 rounded-full transition-colors duration-200 ${
        notifEnabled ? "bg-emerald-500" : "bg-slate-600"
      } relative flex-shrink-0`;
      if (tNotifThumb) tNotifThumb.style.transform = notifEnabled ? "translateX(24px)" : "translateX(0px)";
    }
    if (mookRow) {
      if (notifEnabled) {
        mookRow.classList.remove("hidden");
      } else {
        mookRow.classList.add("hidden");
      }
    }
    if (tMook) {
      tMook.className = `w-12 h-6 rounded-full transition-colors duration-200 ${
        mookEnabled ? "bg-emerald-500" : "bg-slate-600"
      } relative flex-shrink-0`;
      if (tMookThumb) tMookThumb.style.transform = mookEnabled ? "translateX(24px)" : "translateX(0px)";
    }

    const currentTheme = document.documentElement.getAttribute("data-theme") || "emerald";
    app.applyTheme(currentTheme);
  };

  app.settings.init = function () {
    const btnSettings = document.getElementById("btnSettings");
    const settingsModal = document.getElementById("settingsModal");
    const btnCloseSettings = document.getElementById("btnCloseSettings");

    if (btnSettings) {
      btnSettings.addEventListener("click", () => {
        app.triggerHaptic("light");
        app.settings.renderSettings();
        if (settingsModal) settingsModal.classList.remove("hidden");
      });
    }

    if (btnCloseSettings) {
      btnCloseSettings.addEventListener("click", () => {
        app.triggerHaptic("light");
        if (settingsModal) settingsModal.classList.add("hidden");
      });
    }

    if (settingsModal) {
      settingsModal.addEventListener("click", (e) => {
        if (e.target === settingsModal) {
          settingsModal.classList.add("hidden");
        }
      });
    }

    // Переключение уведомлений
    const toggleNotificationsBtn = document.getElementById("toggleNotifications");
    if (toggleNotificationsBtn) {
      toggleNotificationsBtn.addEventListener("click", async () => {
        app.triggerHaptic("medium");
        const uid = getActiveUserId();
        if (app.state.isDemoMode || !uid || uid === "demo") {
          const msg = "Настройки уведомлений доступны только в личном аккаунте.";
          if (app.tg?.showAlert) app.tg.showAlert(msg);
          else alert(msg);
          return;
        }
        try {
          const res = await fetch("/api/settings/toggle-notifications", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ user_id: uid })
          });
          if (res.ok) {
            const json = await res.json();
            if (!app.state.data.settings) app.state.data.settings = {};
            app.state.data.settings.notifications_enabled = json.notifications_enabled;
            app.settings.renderSettings();
          }
        } catch (err) {
          console.error("Ошибка переключения уведомлений:", err);
        }
      });
    }

    // Переключение MOOK
    const toggleMookBtn = document.getElementById("toggleMook");
    if (toggleMookBtn) {
      toggleMookBtn.addEventListener("click", async () => {
        app.triggerHaptic("medium");
        const uid = getActiveUserId();
        if (app.state.isDemoMode || !uid || uid === "demo") {
          const msg = "Настройки уведомлений доступны только в личном аккаунте.";
          if (app.tg?.showAlert) app.tg.showAlert(msg);
          else alert(msg);
          return;
        }
        try {
          const res = await fetch("/api/settings/toggle-mook", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ user_id: uid })
          });
          if (res.ok) {
            const json = await res.json();
            if (!app.state.data.settings) app.state.data.settings = {};
            app.state.data.settings.notify_mook = json.notify_mook;
            app.settings.renderSettings();
          }
        } catch (err) {
          console.error("Ошибка переключения MOOK:", err);
        }
      });
    }

    // Селектор тем оформления
    const themeContainer = document.getElementById("themeSelectorContainer");
    if (themeContainer) {
      themeContainer.addEventListener("click", (e) => {
        const btn = e.target.closest("[data-theme-btn]");
        if (!btn) return;
        app.triggerHaptic("medium");
        const tid = btn.getAttribute("data-theme-btn");
        if (tid) app.applyTheme(tid);
      });
    }

    document.querySelectorAll(".theme-choice-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        app.triggerHaptic("medium");
        const tid = btn.getAttribute("data-theme-btn");
        if (tid) app.applyTheme(tid);
      });
    });

    const savedTheme = (() => {
      try {
        return localStorage.getItem("tou_app_theme") || "emerald";
      } catch (e) {
        return "emerald";
      }
    })();
    app.applyTheme(savedTheme);

    // Политика конфиденциальности
    const btnPrivacyPolicy = document.getElementById("btnPrivacyPolicy");
    const privacyPolicyModal = document.getElementById("privacyPolicyModal");
    const btnClosePrivacy = document.getElementById("btnClosePrivacy");
    const privacyPolicyText = document.getElementById("privacyPolicyText");

    if (btnPrivacyPolicy) {
      btnPrivacyPolicy.addEventListener("click", async () => {
        app.triggerHaptic("light");
        if (privacyPolicyText && !privacyPolicyText.textContent.trim()) {
          try {
            const res = await fetch("/api/privacy-policy");
            if (res.ok) {
              const json = await res.json();
              const cleanText = (json.policy || "")
                .replace(/<b>/g, "")
                .replace(/<\/b>/g, "")
                .replace(/<i>/g, "")
                .replace(/<\/i>/g, "")
                .replace(/<[^>]+>/g, "");
              privacyPolicyText.textContent = cleanText;
            }
          } catch (err) {
            console.error("Ошибка загрузки политики:", err);
            privacyPolicyText.textContent = "Не удалось загрузить политику конфиденциальности.";
          }
        }
        if (privacyPolicyModal) privacyPolicyModal.classList.remove("hidden");
      });
    }

    if (btnClosePrivacy) {
      btnClosePrivacy.addEventListener("click", () => {
        app.triggerHaptic("light");
        if (privacyPolicyModal) privacyPolicyModal.classList.add("hidden");
      });
    }

    if (privacyPolicyModal) {
      privacyPolicyModal.addEventListener("click", (e) => {
        if (e.target === privacyPolicyModal) {
          privacyPolicyModal.classList.add("hidden");
        }
      });
    }

    // Удаление аккаунта / всех персональных данных
    const btnDeleteAccount = document.getElementById("btnDeleteAccount");
    const deleteConfirmModal = document.getElementById("deleteConfirmModal");
    const btnCancelDeleteAccount = document.getElementById("btnCancelDeleteAccount");
    const btnConfirmDeleteAccount = document.getElementById("btnConfirmDeleteAccount");

    const showUserNotice = (msg) => {
      if (app.tg?.initData && app.tg?.showAlert) {
        try {
          app.tg.showAlert(msg);
          return;
        } catch (e) {}
      }
      alert(msg);
    };

    if (btnDeleteAccount) {
      const performAccountDeletion = async (uid) => {
        if (btnConfirmDeleteAccount) {
          btnConfirmDeleteAccount.disabled = true;
          btnConfirmDeleteAccount.textContent = "Удаление...";
        }
        try {
          const res = await fetch("/api/settings/delete-account", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ user_id: uid })
          });
          const json = res.ok ? await res.json().catch(() => ({})) : {};
          if (res.ok && json.success !== false) {
            try {
              localStorage.removeItem("tou_cached_student_data_" + uid);
              localStorage.removeItem("tou_offline_cache_" + uid);
            } catch (e) {}
            if (deleteConfirmModal) deleteConfirmModal.classList.add("hidden");
            if (settingsModal) settingsModal.classList.add("hidden");
            showUserNotice("✅ Ваши данные успешно удалены. Для повторного входа отправьте /start в боте.");
            app.loadData(false, true);
          } else {
            showUserNotice("❌ Не удалось удалить данные. Попробуйте позже.");
          }
        } catch (err) {
          console.error("Ошибка удаления аккаунта:", err);
          showUserNotice("❌ Ошибка соединения при удалении данных.");
        } finally {
          if (btnConfirmDeleteAccount) {
            btnConfirmDeleteAccount.disabled = false;
            btnConfirmDeleteAccount.textContent = "Да, удалить";
          }
        }
      };

      btnDeleteAccount.addEventListener("click", () => {
        app.triggerHaptic("heavy");
        const uid = getActiveUserId();
        if (app.state.isDemoMode || !uid || uid === "demo") {
          showUserNotice("Вы находитесь в демо-режиме, удаление не требуется.");
          return;
        }
        if (deleteConfirmModal) {
          deleteConfirmModal.classList.remove("hidden");
        } else if (confirm("Вы действительно хотите безвозвратно удалить все свои данные из бота?")) {
          performAccountDeletion(uid);
        }
      });

      if (btnCancelDeleteAccount) {
        btnCancelDeleteAccount.addEventListener("click", () => {
          app.triggerHaptic("light");
          if (deleteConfirmModal) deleteConfirmModal.classList.add("hidden");
        });
      }

      if (deleteConfirmModal) {
        deleteConfirmModal.addEventListener("click", (e) => {
          if (e.target === deleteConfirmModal) {
            deleteConfirmModal.classList.add("hidden");
          }
        });
      }

      if (btnConfirmDeleteAccount) {
        btnConfirmDeleteAccount.addEventListener("click", () => {
          app.triggerHaptic("heavy");
          const uid = getActiveUserId();
          if (uid && uid !== "demo") {
            performAccountDeletion(uid);
          }
        });
      }
    }
  };

})(window.TouApp);
