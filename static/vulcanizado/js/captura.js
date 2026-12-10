// Merma % en vivo: merma ÷ (buenas + merma)
document.addEventListener("input", function (e) {
    const id = e.target.dataset.buenas || e.target.dataset.merma;
    if (!id) return;
    const b = parseInt(document.querySelector('[data-buenas="' + id + '"]').value, 10) || 0;
    const m = parseInt(document.querySelector('[data-merma="' + id + '"]').value, 10) || 0;
    const pct = b + m ? Math.round(m * 1000 / (b + m)) / 10 : 0;
    document.querySelector('[data-merma-de="' + id + '"]').textContent = "Merma " + pct + " %";
});

// Si el administrador manda o cambia los moldes, la pantalla se actualiza sola (cada 20 s y al volver a ella).
// Si ya capturó algo sin guardar, no se le borra: se le avisa para que decida cuándo actualizar.
(function () {
    const script = document.currentScript;
    const firma = script.dataset.firma;
    const url = script.dataset.url;
    if (!url) return;  // revisando un día ya capturado: no hay nada que vigilar
    let capturo = false;
    document.addEventListener("input", function () { capturo = true; });
    document.addEventListener("click", function (e) { if (e.target.closest("[data-paso]")) capturo = true; });

    function avisar() {
        if (document.getElementById("pxCambio")) return;
        const aviso = document.createElement("button");
        aviso.type = "button";
        aviso.id = "pxCambio";
        aviso.className = "px-aviso es-ambar";
        aviso.style.cssText = "width:100%;text-align:left;border:0";
        aviso.innerHTML = '<i class="bi bi-arrow-repeat"></i> Te cambiaron los modelos. Toca aquí para verlos (lo que no guardaste se pierde).';
        aviso.addEventListener("click", function () { window.location.reload(); });
        document.querySelector(".px-cuerpo").prepend(aviso);
        aviso.scrollIntoView({ behavior: "smooth", block: "center" });
    }

    function revisar() {
        if (document.hidden) return;
        fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" } })
            .then(function (r) { return r.ok && !r.redirected ? r.json() : null; })
            .then(function (d) {
                if (!d || d.firma === firma) return;
                if (capturo) avisar(); else window.location.reload();
            })
            .catch(function () { /* sin red: lo intenta en la siguiente vuelta */ });
    }
    window.setInterval(revisar, 20000);
    document.addEventListener("visibilitychange", function () { if (!document.hidden) revisar(); });
})();
