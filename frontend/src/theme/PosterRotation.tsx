import { memo, useEffect, useRef, useState } from 'react';
import './posterRotation.css';
import './posterMotion.css';

const posters = [
  { id: 'red', title: '红楔飞行' },
  { id: 'ice', title: '冰场接力' },
  { id: 'air', title: '航空编队' },
];

// The continuous layer stays mounted when the foreground click sequence replays.
function Passage({ scene }: { scene: string }) {
  return <span className="poster-passage">
    {scene === 'red' && <i className="poster-transmitter" />}
    {scene === 'ice' && <i className="poster-lanes" />}
    {[0, 1, 2].map(index => <i key={index} className="poster-runner" />)}
  </span>;
}

export const PosterRotation = memo(function PosterRotation({ letters }: { letters: React.ReactNode }) {
  const [turn, setTurn] = useState(0);
  const [click, setClick] = useState({ turn: -1, count: 0 });

  useEffect(() => {
    const timer = window.setInterval(() => setTurn(value => value + 1), 30_000);
    return () => window.clearInterval(timer);
  }, []);

  const margins = useRef<HTMLDivElement>(null);
  const banner = useRef<HTMLDivElement>(null);

  // Change speed without restarting an aircraft or a flag mid-pass.
  function tempo(rate: number) {
    for (const area of [margins.current, banner.current]) {
      for (const animation of area?.getAnimations({ subtree: true }) ?? []) {
        if (animation instanceof CSSAnimation && animation.animationName.startsWith('passage-')) {
          animation.updatePlaybackRate(rate);
        }
      }
    }
  }

  const current = turn % posters.length;
  const layer = (index: number) => {
    if (index === current) return turn ? 'incoming' : 'first';
    return turn > 0 && index === (turn - 1) % posters.length ? 'previous' : 'hidden';
  };

  return <>
    <div className="poster-margins" aria-hidden="true" ref={margins}
      onPointerEnter={() => tempo(1.8)} onPointerLeave={() => tempo(1)}>
      {posters.map(({ id }, index) => (
        <div key={id} className={'poster-sheet ' + id} data-layer={layer(index)}>
          {['left', 'right'].map(side => <div key={side} className={'poster-edge ' + side}
            onPointerMove={event => {
              if (event.pointerType !== 'mouse') return;
              event.currentTarget.style.setProperty('--edge-y', event.clientY + 'px');
            }}>
            <Passage scene={id} />
          </div>)}
        </div>
      ))}
    </div>
    <div className="edition-band poster-rotation" ref={banner}
      onPointerEnter={() => tempo(1.65)}
      onPointerMove={event => {
        if (event.pointerType !== 'mouse') return;
        const band = event.currentTarget;
        const rect = band.getBoundingClientRect();
        const title = band.querySelector('.poster-sheet:is([data-layer=first],[data-layer=incoming]) .poster-title');
        if (title) {
          const bounds = title.getBoundingClientRect();
          band.style.setProperty('--poster-letter', String(6 * (event.clientX - bounds.left) / bounds.width - .5));
        }
        band.style.setProperty('--poster-dx', String((event.clientX - rect.left) / rect.width - .5));
        band.style.setProperty('--poster-dy', String((event.clientY - rect.top) / rect.height - .5));
      }}
      onPointerLeave={({ currentTarget }) => {
        tempo(1);
        currentTarget.style.removeProperty('--poster-letter');
        currentTarget.style.removeProperty('--poster-dx');
        currentTarget.style.removeProperty('--poster-dy');
      }}>
      {posters.map(({ id }, index) => {
        const face = layer(index);
        // Keep the outgoing pose until the diagonal wipe covers it.
        const play = (index === current && click.turn === turn) || (face === 'previous' && click.turn === turn - 1) ? click.count : 0;
        return <div key={id} aria-hidden="true" className={'poster-sheet ' + id}
          data-layer={face}>
          <div className="poster-stage" data-play={play > 0}>
            <Passage scene={id} />
            <div key={play} className="poster-cast">
              {id === 'red' && <><i className="poster-wedge" /><i className="poster-worker" /></>}
              <span className="poster-title">{letters}</span>
              {id === 'ice' ? <i className="poster-skater" /> : <>
                {[0, 1, 2, 3, 4].map(i => <i key={i} className="poster-wing" style={{ animationDelay: i * 135 + 'ms', animationDuration: 1.5 + i * .1 + 's' }} />)}
                {id === 'air' && <i className="poster-depart" />}
                <i className="poster-arrive" />
              </>}
            </div>
          </div>
        </div>;
      })}
      <button type="button" aria-label={'播放构成主义海报动效：' + posters[current].title}
        onClick={() => setClick(value => ({ turn, count: value.count + 1 }))} />
    </div>
  </>;
});
