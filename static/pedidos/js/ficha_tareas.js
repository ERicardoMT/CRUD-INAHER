// ✓ y Quién de cada tarea: se guardan igual que en Designación diaria
async function guardarTarea(url, datos) {
    const r = await fetch(url, {
        method: "POST",
        headers: {
            "X-CSRFToken": document.querySelector("[name=csrfmiddlewaretoken]").value,
            "X-Requested-With": "XMLHttpRequest",
        },
        body: datos,
    });
    const respuesta = await r.json();
    if (!respuesta.ok) throw new Error(respuesta.error);
}

document.querySelectorAll(".ficha-check").forEach((casilla) => {
    casilla.addEventListener("change", async () => {
        casilla.disabled = true;
        try {
            await guardarTarea(casilla.dataset.url);
            window.location.reload();   // avance del pedido y de cada partida, ya recalculados
        } catch (e) {
            casilla.checked = !casilla.checked;
            casilla.disabled = false;
            window.alert(e.message || "No se pudo guardar.");
        }
    });
});

document.querySelectorAll(".ficha-quien").forEach((lista) => {
    let anterior = lista.value;
    lista.addEventListener("change", async () => {
        lista.disabled = true;
        const datos = new FormData();
        datos.append("campo", "quien");
        datos.append("valor", lista.value);
        datos.append("ligero", "1");
        try {
            await guardarTarea(lista.dataset.url, datos);
            anterior = lista.value;
        } catch (e) {
            lista.value = anterior;
            window.alert(e.message || "No se pudo guardar.");
        }
        lista.disabled = false;
    });
});
