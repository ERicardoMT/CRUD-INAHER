/* Captura móvil: campos por destino, fotografías y firma táctil sin dependencias. */
(() => {
  const form = document.getElementById("formEnvio");
  if (!form) return;

  const tipo = form.querySelector('[name="tipo"]');
  const paqueteria = form.querySelector('[name="paqueteria"]');
  const medioLocal = form.querySelector('[name="medio_local"]');
  const finalizar = form.querySelector('[data-finalizar]');
  const firma = document.getElementById("firmaCanvas");
  const firmaInput = document.getElementById("firmaData");
  const limpiar = document.getElementById("limpiarFirma");
  const fotos = {
    producto: form.querySelector('[name="foto_producto"]'),
    caja: form.querySelector('[name="foto_caja"]'),
  };
  let firmada = false;
  let pintando = false;
  const ctx = firma ? firma.getContext("2d") : null;

  function seccion(campo, visible) {
    const elemento = form.querySelector(`[data-campo="${campo}"]`);
    if (elemento) elemento.hidden = !visible;
  }

  function refrescar() {
    const local = tipo && tipo.value === "LOCAL";
    const viaPaqueteria = !local || medioLocal && medioLocal.value === "PAQUETERIA";
    seccion("medio_local", local);
    seccion("recibe", local);
    seccion("guia", !local);
    seccion("peso_kg", !local);
    seccion("paqueteria", viaPaqueteria);
    seccion("paqueteria_otra", viaPaqueteria && paqueteria && paqueteria.value === "OTRA");
    const seccionFirma = form.querySelector("[data-firma-seccion]");
    if (seccionFirma) seccionFirma.hidden = !local;

    if (finalizar) {
      const productoListo = form.dataset.producto === "1" || fotos.producto?.files.length > 0;
      const cajaLista = form.dataset.caja === "1" || fotos.caja?.files.length > 0;
      const firmaLista = !local || form.dataset.firma === "1" || firmada;
      const estadoListo = form.dataset.estado === "LISTO";
      finalizar.disabled = !(productoListo && cajaLista && firmaLista && estadoListo);
    }
  }

  if (ctx) {
    function blanco() {
      ctx.fillStyle = "white";
      ctx.fillRect(0, 0, firma.width, firma.height);
      ctx.lineWidth = 3;
      ctx.strokeStyle = "#1c2c42";
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
    }
    function coordenadas(e) {
      const r = firma.getBoundingClientRect();
      return [(e.clientX - r.left) * firma.width / r.width, (e.clientY - r.top) * firma.height / r.height];
    }
    blanco();
    firma.addEventListener("pointerdown", e => {
      e.preventDefault();
      firma.setPointerCapture(e.pointerId);
      pintando = true;
      const [x, y] = coordenadas(e);
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(x + 0.1, y + 0.1);
      ctx.stroke();
      firmada = true;
      refrescar();
    });
    firma.addEventListener("pointermove", e => {
      if (!pintando) return;
      const [x, y] = coordenadas(e);
      ctx.lineTo(x, y);
      ctx.stroke();
    });
    for (const evento of ["pointerup", "pointercancel", "lostpointercapture"]) {
      firma.addEventListener(evento, () => { pintando = false; });
    }
    limpiar?.addEventListener("click", () => {
      blanco();
      firmada = false;
      if (firmaInput) firmaInput.value = "";
      refrescar();
    });
  }

  form.addEventListener("submit", e => {
    if (firmaInput) firmaInput.value = tipo?.value === "LOCAL" && firmada ? firma.toDataURL("image/png") : "";
    if (e.submitter?.value === "finalizar") {
      if (!window.confirm("¿Confirmas la salida? Se guardará la evidencia y no podrás modificar el registro finalizado.")) {
        e.preventDefault();
      }
    }
  });
  for (const elemento of [tipo, paqueteria, medioLocal, ...Object.values(fotos)]) {
    elemento?.addEventListener("change", refrescar);
  }
  refrescar();
})();
