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
  return <div className="edition-band poster-rotation">
    {posters.map(({ id }, index) => {
      const active = index === current;
      const previous = turn > 0 && index === (turn - 1) % posters.length;
      // Keep the outgoing pose until the diagonal wipe covers it.
      const play = (active && click.turn === turn) || (previous && click.turn === turn - 1) ? click.count : 0;
      return <div key={id} aria-hidden="true" className={'poster-sheet ' + id}
        data-layer={active ? (turn ? 'incoming' : 'first') : previous ? 'previous' : 'hidden'}>
        <div className="poster-stage" key={play} data-play={play > 0}>
          {id === 'red' && <><i className="poster-wedge" /><i className="poster-worker" /></>}
          <span className="poster-title">{letters}</span>
          {id === 'ice' ? <i className="poster-skater" /> : <>
            {[0, 1, 2, 3, 4].map(i => <i key={i} className="poster-wing" style={{ animationDelay: i * 110 + 'ms' }} />)}
            {id === 'air' && <i className="poster-depart" />}
            <i className="poster-arrive" />
          </>}
        </div>
      </div>;
    })}
    <button type="button" aria-label={'播放构成主义海报动效：' + posters[current].title}
      onClick={() => setClick(value => ({ turn, count: value.count + 1 }))} />
  </div>;
});
