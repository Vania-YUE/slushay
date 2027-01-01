import { preferences, type Account } from './api/session';
import { Skeleton, Tooltips } from './components/Studio';
import React, { Suspense, lazy, useCallback, useEffect, useState } from 'react';
import { api } from './api/client';
import { YouTubeShelf } from './media/playerAdapter';
import { LibraryView } from './components/LibraryView';
import { hasCompletedOnboardingTour, OnboardingTour } from './components/OnboardingTour';
import {
  dismissWelcomeNoticePermanently,
  isWelcomeNoticeDismissed,
  shouldAutoShowTelemetryPrompt,
  shouldAutoShowWelcomeNotice,
  WelcomeNoticeModal,
} from './components/WelcomeNoticeModal';
import { UpdateBanner } from './components/UpdateBanner';
import { AppearanceProvider } from './theme/Appearance';
import type { LiteraryTheme } from './splash/literaryThemes';

const WorkbenchView = lazy(() =>
  import('./components/WorkbenchView').then((m) => ({ default: m.WorkbenchView })),
);
const SettingsModal = lazy(() =>
  import('./components/SettingsModal').then((m) => ({ default: m.SettingsModal })),
);
const CorpusDrawer = lazy(() =>
  import('./components/CorpusDrawer').then((m) => ({ default: m.CorpusDrawer })),
);
const LiterarySplashOverlay = lazy(() =>
  import('./splash/LiterarySplashOverlay').then((m) => ({ default: m.LiterarySplashOverlay })),
);
import { primeSplashAudio } from './splash/pixelAudio';
import {
  isSplashEnabled,
  isSplashSoundEnabled,
  selectNextSplashTheme,
  shouldPlayVideoSplash,
  SPLASH_ENABLED_KEY,
  SPLASH_SOUND_KEY,
} from './splash/themeSelector';
import type {
  AppUpdateStatus,
  CatalogLesson,
  CatalogTopic,
  LanguageConfig,
  LearningLanguage,
  SettingsTab,
  SystemReadinessStatus,
  TelemetryStatus,
  VideoItem,
} from './types';
import { getCurrentThemeId, setTelemetryEnabledCache, trackUsageEvent } from './utils/telemetry';
import { offlineCache } from './offline/offlineCache';
import { subscribeIncomingShares } from './native/androidBridge';
import { applyTheme, readInitialDark, toggleThemeWithReveal } from './theme/toggleTheme';

function routeVideo() {
  const match = location.hash.match(/^#study\/(\d+)$/);
  return match ? Number(match[1]) : null;
}

function parseLearningLanguage(value: string | null): LearningLanguage {
  return value === 'en' || value === 'es' || value === 'ru' ? value : 'ru';
}

export function App({ user }: { user: Account }) {
  const youtubeShelf = React.useMemo(() => new YouTubeShelf(), [user.id]);
  useEffect(() => () => youtubeShelf.clear(), [youtubeShelf]);
  const [videos, setVideos] = useState<VideoItem[]>([]);
  const [catalogTopics, setCatalogTopics] = useState<CatalogTopic[]>([]);
  const [catalogLessons, setCatalogLessons] = useState<CatalogLesson[]>([]);
  const [languages, setLanguages] = useState<LanguageConfig[]>([]);
  const [activeLanguage, setActiveLanguage] = useState<LearningLanguage>(() =>
    parseLearningLanguage(preferences.getItem('slushay_lang')),
  );

  const repairCourse = React.useRef<(() => void) | null>(null);
  const [activeVideoId, setActiveVideoId] = useState<number | null>(routeVideo);
  const [initialSeekMs, setInitialSeekMs] = useState<number | undefined>(undefined);
  const [navigation, setNavigation] = useState(0);
  const [networkError,setNetworkError] = useState(false);
  const [booting,setBooting] = useState(true);
  const pending = React.useRef(0);
  const [settingsTab, setSettingsTab] = useState<SettingsTab | null>(null);
  const [readiness, setReadiness] = useState<SystemReadinessStatus | null>(null);
  const [showCorpus, setShowCorpus] = useState(false);
  const [corpusInitialTab, setCorpusInitialTab] = useState<'items' | 'review' | 'history' | 'notes' | 'search' | 'stats'>('items');
  const [tourOpen, setTourOpen] = useState(false);
  const [welcomeDismissedForever, setWelcomeDismissedForever] = useState<boolean>(isWelcomeNoticeDismissed);
  const [welcomeDismissedSession, setWelcomeDismissedSession] = useState(false);
  const [forceShelfSignal, setForceShelfSignal] = useState(0);
  const tourAutoCheckedRef = React.useRef(false);
  const [incomingShare, setIncomingShare] = useState<{ id: number; text: string } | null>(null);
  const [updateStatus, setUpdateStatus] = useState<AppUpdateStatus | null>(null);
  const [updateBannerDismissed, setUpdateBannerDismissed] = useState(false);
  const lastNotifiedVersionRef = React.useRef('');
  const [telemetryStatus, setTelemetryStatus] = useState<TelemetryStatus | null>(null);
  const [telemetryBusy, setTelemetryBusy] = useState(false);
  const [telemetryDismissedSession, setTelemetryDismissedSession] = useState(false);

  const [dark, setDark] = useState<boolean>(readInitialDark);
  const darkRef = React.useRef(dark);
  darkRef.current = dark;
  const [pauseOnLookup, setPauseOnLookup] = useState<boolean>(
    () => preferences.getItem('slushay_pause_lookup') !== '0',
  );
  const [readingFont, setReadingFont] = useState<'serif' | 'sans'>(
    () => (preferences.getItem('slushay_reading_font') === 'sans' ? 'sans' : 'serif'),
  );
  const [splashEnabled, setSplashEnabled] = useState<boolean>(isSplashEnabled);
  const [splashSound, setSplashSound] = useState<boolean>(isSplashSoundEnabled);
  const [activeSplash, setActiveSplash] = useState<{ key: number; theme: LiteraryTheme } | null>(null);
  const [splashBrandHidden, setSplashBrandHidden] = useState(false);
  const [splashBrandLanded, setSplashBrandLanded] = useState(false);
  const settleTimerRef = React.useRef<number | null>(null);

  const revealWorkbenchBrand = useCallback((withSettlePulse = false) => {
    setSplashBrandHidden(false);
    if (withSettlePulse) {
      setSplashBrandLanded(true);
      if (settleTimerRef.current) window.clearTimeout(settleTimerRef.current);
      settleTimerRef.current = window.setTimeout(() => {
        setSplashBrandLanded(false);
        settleTimerRef.current = null;
      }, 450);
    }
  }, []);

  useEffect(() => {
    applyTheme(dark);
  }, [dark]);

  const handleToggleDark = useCallback((e: React.MouseEvent<HTMLButtonElement>) => {
    const nextDark = !darkRef.current;
    darkRef.current = nextDark;
    toggleThemeWithReveal(e, nextDark, setDark);
  }, []);

  useEffect(() => {
    preferences.setItem('slushay_pause_lookup', pauseOnLookup ? '1' : '0');
  }, [pauseOnLookup]);

  useEffect(() => {
    document.documentElement.dataset.readingFont = readingFont;
    preferences.setItem('slushay_reading_font', readingFont);
  }, [readingFont]);

  useEffect(() => {
    preferences.setItem(SPLASH_ENABLED_KEY, splashEnabled ? '1' : '0');
  }, [splashEnabled]);

  useEffect(() => {
    preferences.setItem(SPLASH_SOUND_KEY, splashSound ? '1' : '0');
  }, [splashSound]);

  useEffect(() => {
    preferences.setItem('slushay_lang', activeLanguage);
  }, [activeLanguage]);

  const refreshLanguages = useCallback(async () => {
    try {
      const list = await api.listLanguages();
      setLanguages(list);
    } catch {
      // ignore if booting
    }
  }, []);

  const refreshCatalog = useCallback(async () => {
    try {
      const [topics, lessons] = await Promise.all([
        api.listCatalogTopics('all'),
        api.listCatalogLessons({ language_code: 'all' }),
      ]);
      setCatalogTopics(topics);
      setCatalogLessons(lessons);
      void offlineCache.saveCatalog('all', topics, lessons);
    } catch {
      const cached = await offlineCache.getCatalog('all');
      if (cached) {
        setCatalogTopics(cached.topics);
        setCatalogLessons(cached.lessons);
      }
    }
  }, []);

  const refreshVideos = useCallback(async () => {
    const id = ++pending.current;
    try {
      const list = await api.listVideos('all');
      if (id === pending.current) {
        setVideos(list);
        setNetworkError(false);
      }
    } catch {
      if(id === pending.current) setNetworkError(true);
    } finally {
      if(id === pending.current) setBooting(false);
    }
    void refreshCatalog();
  }, [refreshCatalog]);

  const refreshReadiness = useCallback(async () => {
    try {
      const st = await api.getSystemReadiness();
      setReadiness(st);
    } catch {
      // ignore during offline/boot
    }
  }, []);

  useEffect(() => {
    refreshLanguages();
    refreshReadiness();
  }, [refreshLanguages, refreshReadiness]);

  useEffect(() => {
    refreshVideos();
  }, [refreshVideos]);

  const welcomeNoticeOpen = shouldAutoShowWelcomeNotice({
    booting,
    activeVideoId,
    dismissedForever: welcomeDismissedForever,
    dismissedSession: welcomeDismissedSession,
  });

  const telemetryPromptOnly = shouldAutoShowTelemetryPrompt({
    booting,
    activeVideoId,
    welcomeNoticeOpen,
    isAdmin: user.role === 'admin',
    consent: telemetryStatus?.consent,
    dismissedSession: telemetryDismissedSession,
  });

  const handleTelemetryStatusChange = useCallback((next: TelemetryStatus) => {
    setTelemetryStatus(next);
    setTelemetryEnabledCache(next.enabled);
  }, []);

  const handleDecideTelemetry = useCallback(
    async (consent: 'accepted' | 'declined') => {
      setTelemetryBusy(true);
      try {
        const next = await api.setTelemetryConsent({
          consent,
          language: activeLanguage,
          theme: getCurrentThemeId(),
        });
        handleTelemetryStatusChange(next);
      } catch {
        // Never trap the user in a modal if telemetry consent request fails
      } finally {
        setTelemetryDismissedSession(true);
        setTelemetryBusy(false);
      }
    },
    [activeLanguage, handleTelemetryStatusChange],
  );

  useEffect(() => {
    let active = true;
    api
      .getTelemetryStatus()
      .then((st) => {
        if (!active) return;
        handleTelemetryStatusChange(st);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [handleTelemetryStatusChange]);

  // Auto-open interactive onboarding tour once for brand-new users (after welcome notice is closed)
  useEffect(() => {
    if (booting || welcomeNoticeOpen || telemetryPromptOnly || tourAutoCheckedRef.current || activeVideoId !== null) return;
    tourAutoCheckedRef.current = true;
    if (hasCompletedOnboardingTour()) return;
    const hasRealCourses = videos.some((v) => v.channel !== 'Слушай Built-in Fixture');
    if (hasRealCourses) return;
    const timer = window.setTimeout(() => setTourOpen(true), 450);
    return () => window.clearTimeout(timer);
  }, [booting, welcomeNoticeOpen, activeVideoId, videos]);

  const handleStartTour = useCallback(() => {
    setShowCorpus(false);
    setSettingsTab(null);
    setTourOpen(true);
  }, []);

  const handleUpdateStatusChange = useCallback((next: AppUpdateStatus) => {
    setUpdateStatus((prev) => {
      if (
        prev &&
        prev.state === 'restarting' &&
        next.state === 'restarting' &&
        prev.current_version === next.current_version &&
        next.progress < prev.progress
      ) {
        return { ...next, progress: prev.progress, message: prev.message || next.message };
      }
      return next;
    });
    if (
      next.update_available &&
      !next.ignored &&
      next.latest_version &&
      next.latest_version !== lastNotifiedVersionRef.current
    ) {
      lastNotifiedVersionRef.current = next.latest_version;
      setUpdateBannerDismissed(false);
    }
  }, []);

  useEffect(() => {
    if (user.role !== 'admin') return;
    let active = true;
    let lastCheckedAt = 0;

    const runCheck = (force = false) => {
      lastCheckedAt = Date.now();
      api
        .getAppUpdate(force)
        .then((res) => {
          if (active) handleUpdateStatusChange(res);
        })
        .catch(() => {});
    };

    // Bypass stale cache on fresh page load so newly published releases appear immediately
    const initialTimer = window.setTimeout(() => runCheck(true), 800);
    const intervalTimer = window.setInterval(() => runCheck(false), 2 * 60 * 1000);
    const onResume = () => {
      if (document.visibilityState === 'visible' && Date.now() - lastCheckedAt > 60 * 1000) {
        runCheck(false);
      }
    };
    document.addEventListener('visibilitychange', onResume);
    window.addEventListener('focus', onResume);
    return () => {
      active = false;
      window.clearTimeout(initialTimer);
      window.clearInterval(intervalTimer);
      document.removeEventListener('visibilitychange', onResume);
      window.removeEventListener('focus', onResume);
    };
  }, [user.role, handleUpdateStatusChange]);

  const handleSelectLanguage = useCallback((lang: LearningLanguage) => {
    if (lang === 'ru' || lang === 'en' || lang === 'es') {
      setActiveLanguage(lang);
      trackUsageEvent(undefined, { language: lang });
    }
  }, []);

  useEffect(() => {
    return subscribeIncomingShares((text) => {
      setShowCorpus(false);
      setSettingsTab(null);
      setActiveSplash(null);
      setActiveVideoId(null);
      if (location.hash.startsWith('#study/')) {
        history.replaceState(null, '', location.pathname);
      }
      setIncomingShare({ id: Date.now(), text });
    });
  }, []);

  useEffect(() => {
    const back = () => {
      setShowCorpus(false);
      setSettingsTab(null);
      setInitialSeekMs(undefined);
      setActiveSplash(null);
      setSplashBrandHidden(false);
      setActiveVideoId(routeVideo());
      if (!routeVideo()) void refreshVideos();
    };
    window.addEventListener('popstate', back);
    return () => window.removeEventListener('popstate', back);
  }, [refreshVideos]);

  const handleOpenVideo = (id: number, seekMs?: number) => {
    const target = videos.find((v) => v.id === id) || catalogLessons.find((v) => v.id === id);
    if (target?.language_code === 'ru' || target?.language_code === 'en' || target?.language_code === 'es') {
      setActiveLanguage(target.language_code);
    }
    if (shouldPlayVideoSplash(splashEnabled)) {
      primeSplashAudio(splashSound);
      const nextTheme = selectNextSplashTheme();
      setSplashBrandLanded(false);
      setSplashBrandHidden(true);
      setActiveSplash({ key: Date.now(), theme: nextTheme });
    } else {
      setActiveSplash(null);
      setSplashBrandHidden(false);
      setSplashBrandLanded(false);
    }
    if (routeVideo() !== id) history.pushState(null, '', '#study/' + id);
    setNavigation(n => n + 1);
    setInitialSeekMs(seekMs);
    setActiveVideoId(id);
  };



  return (
    <AppearanceProvider setDark={setDark}>
      {user.role === 'admin' && (
        <UpdateBanner
          status={updateStatus}
          dismissed={updateBannerDismissed}
          onStatusChange={handleUpdateStatusChange}
          onDismissSession={() => setUpdateBannerDismissed(true)}
        />
      )}
      {networkError && <button className="server-warning" onClick={() => {refreshLanguages(); refreshVideos();}}>本地服务连接失败，点击重试</button>}
      <Tooltips/>
      {activeVideoId === null && booting ? <Skeleton/> : activeVideoId === null ? (
        <LibraryView
          user={user}
          incomingShare={incomingShare}
          onConsumeShare={() => setIncomingShare(null)}
          onOpenProxy={user.role === 'admin' ? () => setSettingsTab('sync') : undefined}
          videos={videos}
          catalogTopics={catalogTopics}
          catalogLessons={catalogLessons}
          activeLanguage={activeLanguage}
          languages={languages}
          dark={dark}
          onSelectLanguage={handleSelectLanguage}
          onToggleDark={handleToggleDark}
          onOpenVideo={(id) => handleOpenVideo(id)}
          onRefresh={refreshVideos}
          readiness={readiness}
          onReadinessChange={setReadiness}
          updateStatus={user.role === 'admin' ? updateStatus : null}
          onUpdateStatusChange={handleUpdateStatusChange}
          onRevealUpdateBanner={() => setUpdateBannerDismissed(false)}
          forceShelfSignal={forceShelfSignal}
          onStartTour={handleStartTour}
          onOpenSettings={(tab?: SettingsTab) => setSettingsTab(tab || 'account')}
          onOpenCorpus={(tab?: 'items' | 'review' | 'history' | 'notes' | 'search' | 'stats') => {
            setCorpusInitialTab(tab || 'items');
            setShowCorpus(true);
          }}
        />
      ) : (
        <Suspense fallback={<Skeleton />}>
          <WorkbenchView
            youtubeShelf={youtubeShelf}
            key={navigation}
            user={user}
            catalogTopics={catalogTopics}
            repairRef={repairCourse}
            videoId={activeVideoId}
            initialSeekMs={initialSeekMs}
            languages={languages}
            activeLanguage={activeLanguage}
            dark={dark}
            pauseOnLookup={pauseOnLookup}
            splashDocking={splashBrandHidden}
            splashLanded={splashBrandLanded}
            readiness={readiness}
            onReadinessChange={setReadiness}
            updateStatus={user.role === 'admin' ? updateStatus : null}
            onUpdateStatusChange={handleUpdateStatusChange}
            onRevealUpdateBanner={() => setUpdateBannerDismissed(false)}
            onSyncLanguage={handleSelectLanguage}
            onToggleDark={handleToggleDark}
            onBack={() => {
              history.replaceState(null,'',location.pathname);
              setActiveSplash(null);
              setSplashBrandHidden(false);
              setSplashBrandLanded(false);
              setActiveVideoId(null);
              refreshVideos();
            }}
            onOpenSettings={(tab?: SettingsTab) => setSettingsTab(tab || 'account')}
            onOpenCorpus={(tab?: 'items' | 'review' | 'history' | 'notes' | 'search' | 'stats') => {
              setCorpusInitialTab(tab || 'items');
              setShowCorpus(true);
            }}
          />
        </Suspense>
      )}

      {activeSplash && activeVideoId !== null && (
        <Suspense fallback={null}>
          <LiterarySplashOverlay
            key={activeSplash.key}
            theme={activeSplash.theme}
            soundEnabled={splashSound}
            dark={dark}
            onRevealTargetBrand={revealWorkbenchBrand}
            onFinish={() => {
              setSplashBrandHidden(false);
              setActiveSplash(null);
            }}
          />
        </Suspense>
      )}

      {settingsTab && (
        <Suspense fallback={null}>
          <SettingsModal
            initialTab={settingsTab}
            onRepair={activeVideoId === null ? undefined : () => {
              setSettingsTab(null);
              repairCourse.current?.();
            }}
            user={user}
            activeLanguage={activeLanguage}
            pauseOnLookup={pauseOnLookup}
            onChangePauseOnLookup={setPauseOnLookup}
            readingFont={readingFont}
            onChangeReadingFont={setReadingFont}
            splashEnabled={splashEnabled}
            onChangeSplashEnabled={setSplashEnabled}
            splashSound={splashSound}
            onChangeSplashSound={setSplashSound}
            updateStatus={updateStatus}
            onUpdateStatusChange={(next) => {
              setUpdateStatus(next);
              setUpdateBannerDismissed(false);
            }}
            telemetryStatus={telemetryStatus}
            onTelemetryStatusChange={handleTelemetryStatusChange}
            readiness={readiness}
            onReadinessChange={setReadiness}
            onStartTour={handleStartTour}
            onClose={() => {
              setSettingsTab(null);
              void refreshReadiness();
            }}
          />
        </Suspense>
      )}

      {showCorpus && (
        <Suspense fallback={null}>
          <CorpusDrawer
            initialTab={corpusInitialTab}
            activeLanguage={activeLanguage}
            currentVideoId={activeVideoId ?? undefined}
            onChangeLanguage={handleSelectLanguage}
            onJumpToVideoSentence={(vid, ms) => { setShowCorpus(false); handleOpenVideo(vid, ms); }}
            onClose={() => setShowCorpus(false)}
          />
        </Suspense>
      )}

      <WelcomeNoticeModal
        open={welcomeNoticeOpen || telemetryPromptOnly}
        telemetryOnly={telemetryPromptOnly}
        telemetryStatus={telemetryStatus}
        telemetryBusy={telemetryBusy}
        onDecideTelemetry={user.role === 'admin' ? (c) => void handleDecideTelemetry(c) : undefined}
        onAcknowledge={() => {
          setWelcomeDismissedSession(true);
          setTelemetryDismissedSession(true);
        }}
        onClose={() => {
          setWelcomeDismissedSession(true);
          setTelemetryDismissedSession(true);
        }}
        onDismissForever={() => {
          dismissWelcomeNoticePermanently();
          setWelcomeDismissedForever(true);
          setWelcomeDismissedSession(true);
          setTelemetryDismissedSession(true);
        }}
      />

      <OnboardingTour
        open={tourOpen}
        onEnsureShelf={() => setForceShelfSignal((n) => n + 1)}
        onFinish={() => setTourOpen(false)}
      />
    </AppearanceProvider>
  );
};
