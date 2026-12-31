import { memo, useEffect, useState } from 'react';
import './posterRotation.css';

const posters = [
  { id: 'red', title: '红楔飞行' },
  { id: 'ice', title: '冰场接力' },
  { id: 'air', title: '航空编队' },
];

export const PosterRotation = memo(function PosterRotation({ letters }: { letters: React.ReactNode }) {
  const [turn, setTurn] = useState(0);
  const [click, setClick] = useState({ turn: -1, count: 0 });

  useEffect(() => {
    const timer = window.setInterval(() => setTurn(value => value + 1), 30_000);
    return () => window.clearInterval(timer);
  }, []);

  const current = turn % posters.length;
  const layer = (index: number) => {
    if (index === current) return turn ? 'incoming' : 'first';
    return turn > 0 && index === (turn - 1) % posters.length ? 'previous' : 'hidden';
  };

  return <>
    <div className="poster-margins" aria-hidden="true">
      {posters.map(({ id }, index) => (
        <div key={id} className={'poster-sheet ' + id} data-layer={layer(index)} />
      ))}
    </div>
    <div className="edition-band poster-rotation"
      onPointerMove={event => {
        if (event.pointerType !== 'mouse') return;
        const band = event.currentTarget;
        const rect = band.getBoundingClientRect();
        band.style.setProperty('--poster-dx', String((event.clientX - rect.left) / rect.width - .5));
        band.style.setProperty('--poster-dy', String((event.clientY - rect.top) / rect.height - .5));
      }}
      onPointerLeave={({ currentTarget }) => {
        currentTarget.style.removeProperty('--poster-dx');
        currentTarget.style.removeProperty('--poster-dy');
      }}>
      {posters.map(({ id }, index) => {
        const face = layer(index);
        // Keep the outgoing pose until the diagonal wipe covers it.
        const play = (index === current && click.turn === turn) || (face === 'previous' && click.turn === turn - 1) ? click.count : 0;
        return <div key={id} aria-hidden="true" className={'poster-sheet ' + id}
          data-layer={face}>
          <div className="poster-stage" key={play} data-play={play > 0}>
            {id === 'red' && <><i className="poster-wedge" /><i className="poster-worker" /></>}
            <span className="poster-title">{letters}</span>
            {id === 'ice' ? <i className="poster-skater" /> : <>
              {[0, 1, 2, 3, 4].map(i => <i key={i} className="poster-wing" style={{ animationDelay: i * 135 + 'ms', animationDuration: 1.5 + i * .1 + 's' }} />)}
              {id === 'air' && <i className="poster-depart" />}
              <i className="poster-arrive" />
            </>}
          </div>
        </div>;
      })}
      <button type="button" aria-label={'播放构成主义海报动效：' + posters[current].title}
        onClick={() => setClick(value => ({ turn, count: value.count + 1 }))} />
    </div>
  </>;
});
