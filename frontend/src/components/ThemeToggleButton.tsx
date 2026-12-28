import { Appearance, AppearanceButton } from '../theme/Appearance';
import React from 'react';
import { Moon, Sun } from 'lucide-react';

interface ThemeToggleButtonProps {
  dark: boolean;
  onToggle: (e: React.MouseEvent<HTMLButtonElement>) => void;
  ariaLabel: string;
  tip?: string;
  size?: number;
  className?: string;
}

export function ThemeToggleButton({
  dark,
  onToggle,
  ariaLabel,
  tip,
  size = 18,
  className = '',
}: ThemeToggleButtonProps) {
  const { edition, choose } = React.useContext(Appearance);
  if (edition === 'film') return <AppearanceButton className={className} />;
  const tooltip = tip ?? (dark ? '切换到浅色模式' : '切换到深色模式');
  return (
    <>
    <AppearanceButton className={className} />
    <button
      type="button"
      className={`theme-toggle ${className}`.trim()}
      aria-label={ariaLabel}
      aria-pressed={dark}
      data-tip={tooltip}
      onClick={e => {
        if (edition !== 'classic') choose('classic');
        onToggle(e);
      }}
    >
      <Sun size={size} className="theme-icon sun" aria-hidden="true" />
      <Moon size={size} className="theme-icon moon" aria-hidden="true" />
    </button>
    </>
  );
}
