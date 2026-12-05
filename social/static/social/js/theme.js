const themeToggle = document.getElementById("theme-toggle");
const root = document.documentElement;

function applyTheme(theme) {
    root.dataset.theme = theme;

    try {
        localStorage.setItem("eaglebook-theme", theme);
    } catch (error) {
    }

    if (themeToggle) {
        themeToggle.setAttribute(
            "aria-pressed",
            String(theme === "dark")
        );
    }
}

if (themeToggle) {
    themeToggle.setAttribute(
        "aria-pressed",
        String(root.dataset.theme === "dark")
    );

    themeToggle.addEventListener("click", () => {
        const nextTheme =
            root.dataset.theme === "dark" ? "light" : "dark";

        applyTheme(nextTheme);
    });
}