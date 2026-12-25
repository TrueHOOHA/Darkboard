document.querySelectorAll(".dh-sidenav").forEach((nav) => {
  if (nav.dataset.wired) return;
  nav.dataset.wired = "true";
  const links = [...nav.querySelectorAll("a")];
  const place = (animate) => {
    const chosen = nav.querySelector("a[aria-current]");
    if (!chosen) return;
    nav.toggleAttribute("data-still", !animate);
    nav.style.setProperty("--dh-sidenav-top", chosen.offsetTop + "px");
    nav.setAttribute("data-ready", "");
  };
  links.forEach((link) => link.addEventListener("click", (event) => {
    if (link.getAttribute("href") === "#") event.preventDefault();
    links.forEach((other) => other.removeAttribute("aria-current"));
    link.setAttribute("aria-current", "page");
    place(true);
  }));
  place(false);
  new ResizeObserver(() => place(false)).observe(nav);
});
