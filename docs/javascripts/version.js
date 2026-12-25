// The theme looks up the latest release on GitHub once and keeps the answer for as long as the tab is
// open, so after a release the header went on naming the old version. Forget it when the page is left
// or reloaded: the next one asks again. Links within the site don't load a new page.
addEventListener("pagehide", () => sessionStorage.removeItem(`${__md_scope.pathname}.__source`))
