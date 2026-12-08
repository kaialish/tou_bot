/**
 * ToU Mini App — Управление состоянием и загрузка данных
 */
window.TouApp = window.TouApp || {};

(function (app) {
  const urlParams = new URLSearchParams(window.location.search);
  const initialUserId = app.tg?.initDataUnsafe?.user?.id || urlParams.get("user_id") || "demo";
  const initialIsDemo = urlParams.get("demo") === "1" || initialUserId === "demo";

  // Запоминаем последний выбор рейтинга студентом (Р1 или Р2)
  const savedGradesPart = localStorage.getItem("tou_grades_part");
  const initialGradesPart = (savedGradesPart === "2") ? 2 : 1;

  // Загружаем сохранённый кэш для мгновенного отображения без ожидания сети
  let initialData = window.MOCK_DATA;
  if (!initialIsDemo && initialUserId && initialUserId !== "demo") {
    try {
      const rawCache = localStorage.getItem("tou_cached_student_data_" + initialUserId);
      if (rawCache) {
        const parsed = JSON.parse(rawCache);
        if (parsed && parsed.schedule) initialData = parsed;
      }
    } catch (e) {}
  }

  app.urlParams = urlParams;
  app.initialUserId = initialUserId;

  app.state = {
    data: initialData,
    realData: (initialData !== window.MOCK_DATA) ? initialData : null,
    isDemoMode: initialIsDemo,
    activeTab: "tabSchedule",
    selectedDay: app.getTodayWeekdayName(),
    selectedGradesPart: initialGradesPart,
  };

  // Фолбэк на оффлайн-кэш при падении портала университета
  app.fallbackToOfflineCache = function (userId) {
    let localCached = null;
    try {
      const raw = localStorage.getItem("tou_cached_student_data_" + userId);
      if (raw) localCached = JSON.parse(raw);
    } catch (e) {}

    if (localCached && localCached.schedule) {
      console.info("Портал ToU недоступен: загружаем данные из сохраненного локального кэша");
      app.state.data = localCached;
      app.state.realData = localCached;
      app.state.isDemoMode = false;
      if (!app.state.data.student) app.state.data.student = {};
      app.state.data.student.is_offline = true;
      app.state.data.student.portal_down = true;
      app.state.data.student.offline_reason = "Нет связи с сервером бота / порталом ToU";
    } else {
      console.warn("Локальный кэш отсутствует — переключаемся в демо-режим");
      app.state.isDemoMode = true;
      if (window.MOCK_DATA) app.state.data = window.MOCK_DATA;
    }
  };

  let scheduleRefreshPromise = null;
  let fullRefreshPromise = null;
  let modeGeneration = 0;

  function markScheduleStale(student, isStale) {
    const stale = new Set(student.stale_sections || []);
    if (isStale) stale.add("schedule");
    else stale.delete("schedule");
    student.stale_sections = [...stale];
    student.is_offline = stale.size > 0;
  }

  // Один общий запрос для автоматического и ручного обновления.
  app.refreshAll = function () {
    const initData = app.tg?.initData;
    if (app.state.isDemoMode || !initData) return Promise.resolve();
    if (fullRefreshPromise) return fullRefreshPromise;
    const generation = modeGeneration;
    const pendingSchedule = scheduleRefreshPromise;
    const refreshIcon = document.getElementById("refreshIcon");
    refreshIcon?.classList.add("animate-spin");

    const userId = app.tg?.initDataUnsafe?.user?.id || app.urlParams.get("user_id");
    const requestPromise = (async () => {
      try {
        if (pendingSchedule) {
          await pendingSchedule;
          if (generation !== modeGeneration || app.state.isDemoMode) return;
        }
        const response = await fetch("/api/refresh", {
          method: "POST", headers: { "X-Telegram-Init-Data": initData },
        });
        if (response.status === 204) return;
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        if (generation !== modeGeneration || app.state.isDemoMode || !data.schedule || !data.student || data.student.is_demo) return;
        app.state.data = data;
        app.state.realData = data;
        if (userId) {
          try { localStorage.setItem("tou_cached_student_data_" + userId, JSON.stringify(data)); } catch (e) {}
        }
        app.renderAll();
      } catch (err) {
        if (generation !== modeGeneration || app.state.isDemoMode) return;
        const data = app.state.data;
        if (data && !data.student?.is_demo && data.schedule) {
          data.student = data.student || {};
          data.student.stale_sections = ["schedule", "grades", "academic_status"];
          data.student.is_offline = true;
          app.renderAll();
        }
      }
    })().finally(() => {
      if (fullRefreshPromise === requestPromise) {
        fullRefreshPromise = null;
        refreshIcon?.classList.remove("animate-spin");
      }
    });
    fullRefreshPromise = requestPromise;
    return requestPromise;
  };

  // Обновляем только расписание, не затрагивая журнал и академический статус.
  app.refreshSchedule = function () {
    const initData = app.tg?.initData;
    if (app.state.isDemoMode || !initData) return Promise.resolve();
    if (fullRefreshPromise) return fullRefreshPromise;
    if (scheduleRefreshPromise) return scheduleRefreshPromise;

    const generation = modeGeneration;
    const userId = app.tg?.initDataUnsafe?.user?.id || app.urlParams.get("user_id");
    const requestPromise = (async () => {
      try {
        const response = await fetch("/api/schedule/refresh", {
          method: "POST",
          headers: { "X-Telegram-Init-Data": initData },
        });
        if (response.status === 204) return;
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const result = await response.json();
        if (generation !== modeGeneration || app.state.isDemoMode || !result.schedule) return;
        const data = app.state.data;
        if (!data || data.student?.is_demo) return;
        data.student = data.student || {};
        if (!result.is_offline || result.last_updated) {
          data.schedule = result.schedule;
          data.live_widget = result.live_widget;
          data.student.last_updated = result.last_updated;
        }
        markScheduleStale(data.student, result.is_offline);
        app.state.realData = data;
        if (userId) {
          try { localStorage.setItem("tou_cached_student_data_" + userId, JSON.stringify(data)); } catch (e) {}
        }
        app.renderAll();
      } catch (err) {
        if (generation !== modeGeneration || app.state.isDemoMode) return;
        const data = app.state.data;
        if (data && !data.student?.is_demo && data.schedule) {
          data.student = data.student || {};
          markScheduleStale(data.student, true);
          app.renderAll();
        }
      }
    })().finally(() => {
      if (scheduleRefreshPromise === requestPromise) scheduleRefreshPromise = null;
    });
    scheduleRefreshPromise = requestPromise;
    return requestPromise;
  };

  // Загрузка данных с бэкенда
  app.loadData = async function (forceRefresh = false, switchMode = null) {
    const refreshIcon = document.getElementById("refreshIcon");
    if (refreshIcon) refreshIcon.classList.add("animate-spin");

    if (switchMode !== null) {
      modeGeneration++;
      scheduleRefreshPromise = null;
      fullRefreshPromise = null;
      app.state.isDemoMode = switchMode;
    }

    const userId = app.tg?.initDataUnsafe?.user?.id || app.urlParams.get("user_id") || "demo";

    try {
      if (app.state.isDemoMode) {
        const offlineSuffix = app.urlParams.get("offline") === "1" ? "&offline=1" : "";
        const endpoint = `/api/student-data?demo=1${offlineSuffix}`;
        const response = await fetch(endpoint);
        if (response.ok) {
          const json = await response.json();
          if (json && json.schedule) {
            if (app.urlParams.get("offline") === "1") {
              json.student = json.student || {};
              json.student.is_offline = true;
              json.student.portal_down = true;
              json.student.offline_reason = "Портал tou.edu.kz не отвечает (таймаут 7с)";
              json.student.last_updated = json.student.last_updated || "07.12.2026 в 17:30";
            }
            app.state.data = json;
          }
        } else if (window.MOCK_DATA) {
          app.state.data = window.MOCK_DATA;
        }
      } else {
        const endpoint = forceRefresh ? `/api/refresh?user_id=${userId}` : `/api/student-data?user_id=${userId}`;
        const response = await fetch(endpoint);
        if (response.ok) {
          const json = await response.json();
          if (json && json.schedule) {
            app.state.data = json;
            app.state.realData = json;
            if (json.student?.is_demo) {
              app.state.isDemoMode = true;
            } else {
              try {
                localStorage.setItem("tou_cached_student_data_" + userId, JSON.stringify(json));
              } catch (e) {}
            }
          }
        } else if (response.status === 503) {
          const errJson = await response.json().catch(() => ({}));
          if (errJson.maintenance) {
            const maintText = errJson.message || "Сейчас проводятся технические работы. Попробуйте чуть позже.";
            const mainEl = document.querySelector("main");
            if (mainEl) {
              mainEl.innerHTML = `
                <div class="mt-10 p-6 rounded-2xl glass-card border border-amber-500/40 text-center space-y-3">
                  <div class="text-4xl">🔧</div>
                  <h2 class="text-base font-bold text-white">Проводятся технические работы</h2>
                  <p class="text-xs text-slate-300 leading-relaxed">${maintText}</p>
                </div>
              `;
            }
            return;
          }
          app.fallbackToOfflineCache(userId);
        } else {
          console.warn("Бэкенд вернул статус", response.status, "— активируем оффлайн-кэш");
          app.fallbackToOfflineCache(userId);
        }
      }
    } catch (err) {
      console.info("Сервер или сеть недоступны, проверяем оффлайн-кэш:", err);
      app.fallbackToOfflineCache(userId);
    } finally {
      if (refreshIcon) {
        setTimeout(() => {
          if (!fullRefreshPromise) refreshIcon.classList.remove("animate-spin");
        }, 500);
      }
      app.renderAll();
    }
  };

  // Отрисовка всех экранов
  app.renderAll = function () {
    app.renderHeader();
    if (app.schedule?.renderLiveWidget) app.schedule.renderLiveWidget();
    if (app.schedule?.renderWeekDaySelector) app.schedule.renderWeekDaySelector();
    if (app.schedule?.renderLessons) app.schedule.renderLessons(app.state.selectedDay);
    if (app.grades?.updateGradesPartButtons) app.grades.updateGradesPartButtons();
    if (app.grades?.renderGrades) app.grades.renderGrades(app.state.selectedGradesPart);
    if (app.status?.renderStatus) app.status.renderStatus();
    if (app.settings?.renderSettings) app.settings.renderSettings();
  };

  // Отрисовка шапки профиля
  app.renderHeader = function () {
    const student = app.state.data?.student || {};
    const nameEl = document.getElementById("headerStudentName");
    const subEl = document.getElementById("headerSubtext");
    const demoNoticeBanner = document.getElementById("demoNoticeBanner");
    const demoIcon = document.getElementById("demoIcon");
    const demoBtnLabel = document.getElementById("demoBtnLabel");
    const btnToggleDemo = document.getElementById("btnToggleDemo");

    const isDemo = app.state.isDemoMode || student.is_demo;

    if (nameEl) {
      nameEl.textContent = isDemo
        ? "Демо Студент"
        : (student.name || app.tg?.initDataUnsafe?.user?.first_name || "Студент ToU");
    }
    if (subEl) {
      subEl.textContent = isDemo
        ? "Торайгыров Университет (Демо-режим)"
        : (student.login ? `Логин: ${student.login}` : "Торайгыров Университет");
    }
    const offlineCacheBanner = document.getElementById("offlineCacheBanner");
    const offlineCacheReason = document.getElementById("offlineCacheReason");
    const offlineCacheSince = document.getElementById("offlineCacheSince");
    const showOfflineAlert = Boolean(student.is_offline || student.portal_down) && (!isDemo || app.urlParams.get("offline") === "1");

    if (offlineCacheBanner) {
      if (showOfflineAlert) {
        offlineCacheBanner.classList.remove("hidden");
        if (offlineCacheReason) {
          offlineCacheReason.textContent = student.offline_reason || "Портал tou.edu.kz временно не отвечает";
        }
        if (offlineCacheSince) {
          offlineCacheSince.textContent = student.last_updated || "неизвестно";
        }
      } else {
        offlineCacheBanner.classList.add("hidden");
      }
    }
    if (demoNoticeBanner) {
      if (isDemo) {
        demoNoticeBanner.classList.remove("hidden");
      } else {
        demoNoticeBanner.classList.add("hidden");
      }
    }
    if (demoIcon) {
      demoIcon.textContent = isDemo ? "👤" : "🎮";
    }
    if (demoBtnLabel) {
      demoBtnLabel.textContent = isDemo ? "Вход" : "Демо";
    }
    if (btnToggleDemo) {
      btnToggleDemo.title = isDemo ? "Войти в свой аккаунт" : "Переключить в демо-режим";
      if (isDemo) {
        btnToggleDemo.className = "text-[11px] font-semibold px-2.5 py-1.5 rounded-xl bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 hover:bg-emerald-500/30 active:scale-95 transition-all flex items-center space-x-1";
      } else {
        btnToggleDemo.className = "text-[11px] font-semibold px-2.5 py-1.5 rounded-xl bg-slate-800 border border-slate-700/60 text-slate-300 hover:text-white active:scale-95 transition-all flex items-center space-x-1";
      }
    }

    const navTabAdmin = document.getElementById("navTabAdmin");
    if (navTabAdmin) {
      if (student.is_admin) {
        navTabAdmin.classList.remove("hidden");
      } else {
        navTabAdmin.classList.add("hidden");
      }
    }

    const avatarImg = document.getElementById("headerAvatarImg");
    const avatarFallback = document.getElementById("headerAvatarFallback");
    const userId = app.tg?.initDataUnsafe?.user?.id || app.urlParams.get("user_id");

    if (avatarImg && avatarFallback) {
      if (!isDemo && userId && userId !== "demo") {
        const directTgPhoto = app.tg?.initDataUnsafe?.user?.photo_url;
        const photoSrc = directTgPhoto || `/api/user-avatar?user_id=${userId}`;

        avatarImg.onload = () => {
          avatarImg.classList.remove("hidden");
          avatarFallback.classList.add("hidden");
        };
        avatarImg.onerror = () => {
          if (directTgPhoto && !avatarImg.src.includes("/api/user-avatar")) {
            avatarImg.src = `/api/user-avatar?user_id=${userId}`;
          } else {
            avatarImg.classList.add("hidden");
            avatarFallback.classList.remove("hidden");
          }
        };
        avatarImg.src = photoSrc;
      } else {
        avatarImg.classList.add("hidden");
        avatarFallback.classList.remove("hidden");
      }
    }
  };

})(window.TouApp);
