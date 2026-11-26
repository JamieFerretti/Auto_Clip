export default function ({parentElement, data}) {
  const button = parentElement.querySelector('button');
  const status = parentElement.querySelector('[role="status"]');
  let player = null;
  const events = ['volumechange', 'playing', 'pause', 'ended', 'error'];

  function report() {
    if (!player) return;
    if (player.error) {
      status.textContent = 'Playback failed. Download the MP4 and try it in your media player.';
    } else if (player.muted || player.volume === 0) {
      status.textContent = 'Player sound is off. Click Play with sound to enable it.';
    } else {
      const state = player.paused ? 'Paused' : 'Playing';
      status.textContent = `${state}. Player volume ${Math.round(player.volume * 100)}%.`;
    }
  }

  function findPlayer() {
    const container = document.querySelector(`.st-key-${CSS.escape(data.container_key)}`);
    const next = container?.querySelector('video');
    if (next === player) return;
    if (player) events.forEach(event => player.removeEventListener(event, report));
    player = next;
    if (player) events.forEach(event => player.addEventListener(event, report));
    report();
  }

  button.onclick = async () => {
    findPlayer();
    if (!player) {
      status.textContent = 'The video is loading. Try Play with sound again.';
      return;
    }
    // Do this in the click handler, without a Python rerun or autoplay: the
    // browser receives the user gesture needed for audible playback.
    player.defaultMuted = false;
    player.muted = false;
    player.volume = 1;
    if (player.ended) player.currentTime = 0;
    try {
      await player.play();
      report();
    } catch {
      status.textContent = 'The browser blocked playback. Allow sound for this site or download the MP4.';
    }
  };
  // Streamlit may mount/replace the native video after this component starts.
  const observer = new MutationObserver(findPlayer);
  observer.observe(document.body, {childList:true, subtree:true});
  findPlayer();
  return () => {
    observer.disconnect();
    if (player) events.forEach(event => player.removeEventListener(event, report));
    button.onclick = null;
  };
}
