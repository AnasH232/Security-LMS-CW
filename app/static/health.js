const healthLink = document.getElementById("health-link");
const healthResult = document.getElementById("health-result");

healthLink.addEventListener("click", async (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
        return;
    }
    event.preventDefault();
    healthResult.hidden = false;
    healthResult.textContent = "Checking application health…";
    const unavailable = "Health check unavailable.";
    try {
        const response = await fetch(healthLink.href, { cache: "no-store", redirect: "error" });
        const healthy = response.ok && (await response.json()).status === "ok";
        healthResult.textContent = healthy
            ? "SecureLMS is running and connected to PostgreSQL."
            : unavailable;
    } catch {
        healthResult.textContent = unavailable;
    }
});
