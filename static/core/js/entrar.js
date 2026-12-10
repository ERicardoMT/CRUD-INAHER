// Mostrar u ocultar la contraseña
document.querySelector("[data-ver-clave]")?.addEventListener("click", (evento) => {
    const boton = evento.currentTarget;
    const campo = boton.parentElement.querySelector("input");
    const visible = campo.type === "text";
    campo.type = visible ? "password" : "text";
    boton.setAttribute("aria-pressed", String(!visible));
    boton.setAttribute("aria-label", visible ? "Mostrar contraseña" : "Ocultar contraseña");
    boton.querySelector("i").className = visible ? "bi bi-eye" : "bi bi-eye-slash";
});
