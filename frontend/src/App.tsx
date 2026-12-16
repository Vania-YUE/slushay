import React, { useCallback, useEffect, useState } from 'react';
import { api } from './api/client';
import { CorpusDrawer } from './components/CorpusDrawer';
import { LibraryView } from './components/LibraryView';
import { SettingsModal } from './components/SettingsModal';
import { WorkbenchView } from './components/WorkbenchView';
import type { LanguageConfig, LearningLanguage, VideoItem } from './types';

function routeVideo() {
  const match = location.hash.match(/^#study\/(\d+)$/);
  return match ? Number(match[1]) : null;
}

export const App: React.FC = () => {
  const [videos, setVideos] = useState<VideoItem[]>([]);
  const [languages, setLanguages] = useState<LanguageConfig[]>([]);
  const [activeLanguage, setActiveLanguage] = useState<LearningLanguage>(() => {
    const saved = localStorage.getItem('slushay_lang');
    return saved === 'es' ? 'es' : 'ru';
  });
  const [libraryFilter, setLibraryFilter] = useState<LearningLanguage | 'all'>(() => {
    const saved = localStorage.getItem('slushay_lang');
    return saved === 'es' ? 'es' : 'ru';
  });

  const [activeVideoId, setActiveVideoId] = useState<number | null>(routeVideo);
  const [initialSeekMs, setInitialSeekMs] = useState<number | undefined>(undefined);
  const [navigation, setNavigation] = useState(0);
  const [networkError,setNetworkError] = useState(false);
  const pending = React.useRef(0);
  const [showSettings, setShowSettings] = useState(false);
  const [showCorpus, setShowCorpus] = useState(false);

  const [dark, setDark] = useState<boolean>(() => localStorage.getItem('slushay_dark') !== '0');
  const [pauseOnLookup, setPauseOnLookup] = useState<boolean>(
    () => localStorage.getItem('slushay_pause_lookup') !== '0',
  );

  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark);
    localStorage.setItem('slushay_dark', dark ? '1' : '0');
  }, [dark]);

  useEffect(() => {
    localStorage.setItem('slushay_pause_lookup', pauseOnLookup ? '1' : '0');
  }, [pauseOnLookup]);

  useEffect(() => {
    localStorage.setItem('slushay_lang', activeLanguage);
  }, [activeLanguage]);

  const refreshLanguages = useCallback(async () => {
    try {
      const list = await api.listLanguages();
      setLanguages(list);
    } catch {
      // ignore if booting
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
    }
  }, []);

  useEffect(() => {
    refreshLanguages();
  }, [refreshLanguages]);

  useEffect(() => {
    refreshVideos();
  }, [refreshVideos]);

  const handleSelectLanguage = (lang: LearningLanguage) => {
    setActiveLanguage(lang);
    setLibraryFilter(lang);
  };

  useEffect(() => {
    const back = () => {
      setShowCorpus(false);
      setShowSettings(false);
      setInitialSeekMs(undefined);
      setActiveVideoId(routeVideo());
      if (!routeVideo()) void refreshVideos();
    };
    window.addEventListener('popstate', back);
    return () => window.removeEventListener('popstate', back);
  }, [refreshVideos]);

  const handleOpenVideo = (id: number, seekMs?: number) => {
    if (routeVideo() !== id) history.pushState(null, '', '#study/' + id);
    setNavigation(n => n + 1);
    setInitialSeekMs(seekMs);
    setActiveVideoId(id);
  };



  return (
    <>
      {networkError && <button className="server-warning" onClick={() => {refreshLanguages(); refreshVideos();}}>本地服务连接失败，点击重试</button>}
      {activeVideoId === null ? (
        <LibraryView
          videos={videos}
          activeLanguage={activeLanguage}
          libraryFilter={libraryFilter}
          languages={languages}
          dark={dark}
          onSelectLanguage={handleSelectLanguage}
          onChangeLibraryFilter={setLibraryFilter}
          onToggleDark={() => setDark((v) => !v)}
          onOpenVideo={(id) => handleOpenVideo(id)}
          onRefresh={refreshVideos}
          onOpenSettings={() => setShowSettings(true)}
          onOpenCorpus={() => setShowCorpus(true)}
        />
      ) : (
        <WorkbenchView
          key={navigation}
          videoId={activeVideoId}
          initialSeekMs={initialSeekMs}
          languages={languages}
          activeLanguage={activeLanguage}
          dark={dark}
          pauseOnLookup={pauseOnLookup}
          onSyncLanguage={setActiveLanguage}
          onToggleDark={() => setDark((v) => !v)}
          onBack={() => {
            if(libraryFilter !== 'all') setLibraryFilter(activeLanguage);
            history.replaceState(null,'',location.pathname);
            setActiveVideoId(null);
            refreshVideos();
          }}
          onOpenSettings={() => setShowSettings(true)}
          onOpenCorpus={() => setShowCorpus(true)}
        />
      )}

      {showSettings && (
        <SettingsModal
          activeLanguage={activeLanguage}
          pauseOnLookup={pauseOnLookup}
          onChangePauseOnLookup={setPauseOnLookup}
          onClose={() => setShowSettings(false)}
        />
      )}

      {showCorpus && (
        <CorpusDrawer
          activeLanguage={activeLanguage}
          currentVideoId={activeVideoId ?? undefined}
          onChangeLanguage={handleSelectLanguage}
          onJumpToVideoSentence={(vid, ms) => { setShowCorpus(false); handleOpenVideo(vid, ms); }}
          onClose={() => setShowCorpus(false)}
        />
      )}
    </>
  );
};
