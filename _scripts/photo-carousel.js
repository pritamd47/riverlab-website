/*
  arrows for photo carousels (post cards with more than 5 photos).
  each click scrolls one page; an arrow hides at its end of the row.
*/

{
  const onLoad = () => {
    for (const carousel of document.querySelectorAll(".post-excerpt-photos[data-carousel]")) {
      const track = carousel.querySelector(".post-excerpt-photos-track");
      const prev = carousel.querySelector(".photos-prev");
      const next = carousel.querySelector(".photos-next");

      const update = () => {
        prev.hidden = track.scrollLeft <= 1;
        next.hidden = track.scrollLeft + track.clientWidth >= track.scrollWidth - 1;
      };

      const go = (direction) => {
        track.scrollBy({ left: direction * track.clientWidth });
        setTimeout(update, 400); // after the smooth scroll, in case no scroll event fires
      };

      prev.addEventListener("click", () => go(-1));
      next.addEventListener("click", () => go(1));
      track.addEventListener("scroll", update, { passive: true });
      window.addEventListener("resize", update);
      update();
    }
  };

  window.addEventListener("load", onLoad);
}
