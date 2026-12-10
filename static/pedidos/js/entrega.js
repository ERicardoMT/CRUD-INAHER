// Registrar entrega: «¿Cuál?» solo con paquetería «Otra»
document.querySelector('[name="paqueteria"]')?.addEventListener("change", (e) => {
    document.getElementById("paqueteria-otra").hidden = e.target.value !== "OTRA";
});
