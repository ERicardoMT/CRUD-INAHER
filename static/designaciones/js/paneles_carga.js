// «Carga por persona» (junto a Columnas) muestra u oculta los dos paneles; la ✕ de cada uno lo oculta solo a él.
// Si se ocultan los dos, la tabla usa todo el ancho. Se recuerda al volver.
(() => {
    const grid = document.getElementById("designacionGrid");
    const boton = document.querySelector("[data-alternar-carga]");
    const paneles = Array.from(document.querySelectorAll("[data-panel-carga]"));
    let ocultos = [];
    try { ocultos = JSON.parse(localStorage.getItem("carga-paneles-ocultos")) || []; } catch { /* sin memoria */ }
    if (!Array.isArray(ocultos)) ocultos = [];
    const pintar = () => {
        paneles.forEach((p) => { p.hidden = ocultos.includes(p.dataset.panelCarga); });
        const todos = paneles.every((p) => p.hidden);
        grid.classList.toggle("carga-oculta", todos);
        if (boton) boton.setAttribute("aria-expanded", String(!todos));
        try { localStorage.setItem("carga-paneles-ocultos", JSON.stringify(ocultos)); } catch { /* sin memoria */ }
    };
    try { if (localStorage.getItem("carga-oculta") === "1") ocultos = paneles.map((p) => p.dataset.panelCarga); } catch { /* sin memoria */ }
    try { localStorage.removeItem("carga-oculta"); } catch { /* sin memoria */ }  // la memoria de antes (un solo panel)
    pintar();
    if (boton) boton.addEventListener("click", () => {
        ocultos = grid.classList.contains("carga-oculta") ? [] : paneles.map((p) => p.dataset.panelCarga);
        pintar();
    });
    document.querySelectorAll("[data-cerrar-panel]").forEach((x) => x.addEventListener("click", () => {
        ocultos = [...new Set([...ocultos, x.dataset.cerrarPanel])];
        pintar();
    }));

    // Los paneles enseñan a todas las personas sin barra interna (N3): si son más altos que la pantalla,
    // el «top» negativo hace que bajen con la página hasta que se ve su final, y ahí se quedan pegados.
    const zona = document.querySelector(".carga-paneles");
    const acomodar = () => { zona.style.top = `${Math.min(20, window.innerHeight - zona.offsetHeight - 20)}px`; };
    if ("ResizeObserver" in window) new ResizeObserver(acomodar).observe(zona);  // al ocultar un panel o cambiar la carga
    window.addEventListener("resize", acomodar);
    acomodar();
})();
