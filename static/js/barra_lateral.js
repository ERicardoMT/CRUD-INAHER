// Barra lateral: se carga en <head> (sin defer) para que la barra escondida no parpadee al abrir la página.
try { if (localStorage.getItem("sidebar-escondida") === "1") document.documentElement.classList.add("sidebar-escondida"); } catch (e) { /* sin memoria */ }

function toggleSidebar() {
    if (window.matchMedia("(max-width: 760px)").matches) {
        document.querySelector(".sidebar").classList.toggle("is-open-mobile");
        document.getElementById("sidebarOverlay").classList.toggle("is-visible");
        return;
    }
    const escondida = document.documentElement.classList.toggle("sidebar-escondida");
    try { localStorage.setItem("sidebar-escondida", escondida ? "1" : "0"); } catch (e) { /* sin memoria */ }
}
