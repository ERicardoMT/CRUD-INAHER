// La persona de Catálogos importa sobre todo para el Trabajador: se resalta cuando se elige ese rol
(function () {
    const caja = document.getElementById("cajaPersona");
    if (!caja) return;
    function revisar() {
        const rol = document.querySelector('input[name="rol"]:checked');
        caja.classList.toggle("persona-importante", rol && rol.value === "trabajador");
    }
    document.querySelectorAll('input[name="rol"]').forEach(function (r) { r.addEventListener("change", revisar); });
    revisar();
})();

// Botón «Módulos»: junto al botón se ven los que quedaron prendidos.
// Con el rol Administrador se ven todos prendidos y fijos: ya los tiene por su rol.
(function () {
    const caja = document.querySelector("[data-modulos]");
    if (!caja) return;
    const campos = caja.querySelectorAll("[data-modulo]");
    const notaRol = caja.querySelector("[data-modulos-rol]");
    function esAdmin() {
        const rol = document.querySelector('input[name="rol"]:checked');
        return !!rol && rol.value === "administrador";
    }
    // Lo que tiene aparte del rol: al cargar con otro rol, lo que se ve prendido
    if (!esAdmin()) campos.forEach(function (c) { c.dataset.propio = c.checked ? "1" : ""; });
    function porRol() {
        const admin = esAdmin();
        campos.forEach(function (c) {
            c.disabled = admin;
            c.checked = admin || c.dataset.propio === "1";
        });
        if (notaRol) notaRol.hidden = !admin;
        pintar();
    }
    function pintar() {
        let prendidos = 0;
        caja.querySelectorAll("[data-modulo]").forEach(function (campo) {
            caja.querySelector('[data-chip="' + campo.name + '"]').hidden = !campo.checked;
            if (campo.checked) prendidos += 1;
        });
        caja.querySelector("[data-modulos-cuenta]").textContent = prendidos ? "· " + prendidos : "";
        caja.querySelector("[data-ninguno]").hidden = prendidos > 0;
    }
    caja.addEventListener("change", function (e) {
        if (e.target.dataset.modulo !== undefined) e.target.dataset.propio = e.target.checked ? "1" : "";
        pintar();
    });
    document.querySelectorAll('input[name="rol"]').forEach(function (r) { r.addEventListener("change", porRol); });
    porRol();
})();
