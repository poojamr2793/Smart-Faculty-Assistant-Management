document.addEventListener("DOMContentLoaded", () => {
    const themeStorageKey = "smart-faculty-theme";
    let savedTheme = null;

    try {
        savedTheme = localStorage.getItem(themeStorageKey);
    } catch {
        savedTheme = null;
    }

    const prefersDark = window.matchMedia?.("(prefers-color-scheme: dark)").matches;
    const initialTheme = savedTheme === "light" || savedTheme === "dark"
        ? savedTheme
        : prefersDark ? "dark" : "light";

    const applyTheme = (theme, persist = false) => {
        document.documentElement.dataset.theme = theme;

        if (persist) {
            try {
                localStorage.setItem(themeStorageKey, theme);
            } catch {
                // Theme still applies for the current page if storage is unavailable.
            }
        }

        document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
            const darkMode = theme === "dark";
            button.setAttribute("aria-pressed", String(darkMode));
            button.setAttribute("aria-label", `Switch to ${darkMode ? "light" : "dark"} mode`);
            button.querySelector(".theme-toggle-icon").textContent = darkMode ? "☼" : "☾";
            button.querySelector(".theme-toggle-label").textContent = darkMode ? "Light" : "Dark";
        });

        document.dispatchEvent(new CustomEvent("app-theme-change", {
            detail: { theme }
        }));
    };

    applyTheme(initialTheme);
    document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
        button.addEventListener("click", () => {
            const nextTheme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
            applyTheme(nextTheme, true);
        });
    });

    const moreButton = document.querySelector("[data-mobile-more]");
    const moreMenu = document.getElementById("mobile-more-menu");

    if (moreButton && moreMenu) {
        const closeMoreMenu = () => {
            moreMenu.hidden = true;
            moreButton.setAttribute("aria-expanded", "false");
        };

        moreButton.addEventListener("click", () => {
            const expanded = moreButton.getAttribute("aria-expanded") === "true";
            moreMenu.hidden = expanded;
            moreButton.setAttribute("aria-expanded", String(!expanded));
        });

        moreMenu.querySelectorAll("a").forEach((link) => {
            link.addEventListener("click", closeMoreMenu);
        });

        document.addEventListener("click", (event) => {
            if (!moreMenu.contains(event.target) && !moreButton.contains(event.target)) {
                closeMoreMenu();
            }
        });

        document.addEventListener("keydown", (event) => {
            if (event.key === "Escape") {
                closeMoreMenu();
            }
        });
    }

    const studentDialog = document.getElementById("student-dialog");

    if (studentDialog) {
        document.querySelectorAll("[data-open-student-dialog]").forEach((button) => {
            button.addEventListener("click", () => studentDialog.showModal());
        });

        studentDialog.querySelectorAll("[data-close-student-dialog]").forEach((button) => {
            button.addEventListener("click", () => studentDialog.close());
        });

        studentDialog.addEventListener("click", (event) => {
            if (event.target === studentDialog) {
                studentDialog.close();
            }
        });

        if (studentDialog.dataset.openOnLoad === "true") {
            studentDialog.showModal();
        }
    }

    document.querySelectorAll("[data-open-dialog]").forEach((button) => {
        const dialog = document.getElementById(button.dataset.openDialog);
        if (dialog) {
            button.addEventListener("click", () => dialog.showModal());
        }
    });

    document.querySelectorAll("[data-close-dialog]").forEach((button) => {
        const dialog = button.closest("dialog");
        if (dialog) {
            button.addEventListener("click", () => dialog.close());
        }
    });

    document.querySelectorAll(".records-dialog").forEach((dialog) => {
        if (dialog.dataset.openOnLoad === "true") {
            dialog.showModal();
        }

        dialog.addEventListener("click", (event) => {
            if (event.target === dialog) {
                dialog.close();
            }
        });
    });

    document.querySelectorAll("table[data-searchable]").forEach((table) => {
        const rows = Array.from(table.querySelectorAll("tbody tr")).filter(
            (row) => !row.querySelector("td[colspan]")
        );
        const tableBody = table.querySelector("tbody");
        const headers = Array.from(table.querySelectorAll("thead th"));
        const toolbar = document.createElement("div");
        const search = document.createElement("input");
        const filterBar = document.createElement("div");
        const count = document.createElement("span");
        const filters = [];
        const collator = new Intl.Collator(undefined, {
            numeric: true,
            sensitivity: "base"
        });

        toolbar.className = "app-table-toolbar";
        search.className = "app-table-search";
        search.type = "search";
        search.placeholder = `Search ${table.dataset.searchable}...`;
        search.setAttribute("aria-label", `Search ${table.dataset.searchable}`);
        filterBar.className = "app-table-filters";
        count.className = "app-table-count";
        count.setAttribute("aria-live", "polite");
        toolbar.append(search, filterBar, count);
        const scrollContainer = table.closest(
            ".student-table-wrap, .records-table-wrap, .analysis-table-wrap"
        );
        (scrollContainer || table).before(toolbar);

        const filterColumns = (table.dataset.filterColumns || "")
            .split(",")
            .map((index) => Number.parseInt(index, 10))
            .filter((index) => Number.isInteger(index) && headers[index]);

        filterColumns.forEach((columnIndex) => {
            const values = [...new Set(rows.map((row) => (
                row.cells[columnIndex]?.textContent.trim() || ""
            )).filter(Boolean))].sort(collator.compare);

            if (values.length === 0 || values.length > 30) {
                return;
            }

            const filter = document.createElement("select");
            const allOption = document.createElement("option");
            filter.className = "app-table-filter";
            filter.setAttribute("aria-label", `Filter by ${headers[columnIndex].textContent.trim()}`);
            allOption.value = "";
            allOption.textContent = `${headers[columnIndex].textContent.trim()}: All`;
            filter.append(allOption);

            values.forEach((value) => {
                const option = document.createElement("option");
                option.value = value;
                option.textContent = value;
                filter.append(option);
            });

            filterBar.append(filter);
            filters.push({ columnIndex, control: filter });
            filter.addEventListener("change", () => filterRows());
        });

        headers.forEach((header, columnIndex) => {
            const label = header.textContent.trim();
            const button = document.createElement("button");
            const indicator = document.createElement("span");
            button.className = "app-sort-button";
            button.type = "button";
            button.setAttribute("aria-label", `Sort by ${label} ascending`);
            button.textContent = label;
            indicator.className = "app-sort-indicator";
            indicator.setAttribute("aria-hidden", "true");
            indicator.textContent = "↕";
            button.append(indicator);
            header.textContent = "";
            header.append(button);
            header.setAttribute("aria-sort", "none");

            button.addEventListener("click", () => {
                const ascending = header.dataset.sortDirection !== "ascending";
                const direction = ascending ? 1 : -1;
                header.dataset.sortDirection = ascending ? "ascending" : "descending";

                headers.forEach((otherHeader) => {
                    if (otherHeader !== header) {
                        delete otherHeader.dataset.sortDirection;
                        otherHeader.setAttribute("aria-sort", "none");
                        otherHeader.querySelector(".app-sort-indicator").textContent = "↕";
                    }
                });

                header.setAttribute("aria-sort", ascending ? "ascending" : "descending");
                indicator.textContent = ascending ? "↑" : "↓";
                button.setAttribute("aria-label", `Sort by ${label} ${ascending ? "descending" : "ascending"}`);

                rows.sort((leftRow, rightRow) => {
                    const left = leftRow.cells[columnIndex]?.textContent.trim() || "";
                    const right = rightRow.cells[columnIndex]?.textContent.trim() || "";
                    if (!left) return 1;
                    if (!right) return -1;

                    const leftNumber = Number(left.replace(/[%,$\s]/g, ""));
                    const rightNumber = Number(right.replace(/[%,$\s]/g, ""));
                    const numericValues = Number.isFinite(leftNumber) && Number.isFinite(rightNumber);
                    const comparison = numericValues
                        ? leftNumber - rightNumber
                        : collator.compare(left, right);
                    return comparison * direction;
                });

                rows.forEach((row) => tableBody.append(row));
                filterRows();
            });
        });

        const noResults = document.createElement("tr");
        const noResultsCell = document.createElement("td");
        noResultsCell.className = "app-table-no-results";
        noResultsCell.colSpan = Math.max(headers.length, 1);
        noResultsCell.textContent = "No matching records found.";
        noResults.append(noResultsCell);
        noResults.hidden = true;
        if (rows.length) {
            tableBody.append(noResults);
        }

        const filterRows = () => {
            const query = search.value.trim().toLocaleLowerCase();
            let visible = 0;

            rows.forEach((row) => {
                const matchesSearch = row.textContent.toLocaleLowerCase().includes(query);
                const matchesFilters = filters.every(({ columnIndex, control }) => (
                    !control.value || row.cells[columnIndex]?.textContent.trim() === control.value
                ));
                const matches = matchesSearch && matchesFilters;
                row.hidden = !matches;
                visible += Number(matches);
            });

            count.textContent = `${visible} of ${rows.length} records`;
            noResults.hidden = visible !== 0 || rows.length === 0;
        };

        search.addEventListener("input", filterRows);
        filterRows();
    });

    const totalClasses = document.getElementById("total_classes");
    const attendedClasses = document.getElementById("attended_classes");

    if (totalClasses && attendedClasses) {
        const preview = document.createElement("output");
        preview.className = "live-preview";
        preview.setAttribute("aria-live", "polite");
        attendedClasses.after(preview);

        const updateAttendance = () => {
            const total = Number(totalClasses.value);
            const attended = Number(attendedClasses.value);
            attendedClasses.max = total > 0 ? String(total) : "";
            preview.textContent = total > 0 && attendedClasses.value !== ""
                ? `${(attended / total * 100).toFixed(1)}% attendance`
                : "";
        };

        totalClasses.addEventListener("input", updateAttendance);
        attendedClasses.addEventListener("input", updateAttendance);
    }

    const marks = document.getElementById("internal_marks");
    const maxMarks = document.getElementById("max_marks");

    if (marks && maxMarks) {
        const preview = document.createElement("output");
        preview.className = "live-preview";
        preview.setAttribute("aria-live", "polite");
        maxMarks.after(preview);

        const updateMarks = () => {
            const maximum = Number(maxMarks.value);
            const score = Number(marks.value);
            marks.max = maximum > 0 ? String(maximum) : "";
            preview.textContent = maximum > 0 && marks.value !== ""
                ? `${(score / maximum * 100).toFixed(1)}% of maximum marks`
                : "";
        };

        marks.addEventListener("input", updateMarks);
        maxMarks.addEventListener("input", updateMarks);
    }

    const timetableDepartment = document.getElementById("timetable-department");
    const timetableSemester = document.getElementById("timetable-semester");

    if (timetableDepartment && timetableSemester) {
        const semesterOptions = Array.from(timetableSemester.options)
            .filter((option) => option.dataset.department);
        const updateSemesters = () => {
            semesterOptions.forEach((option) => {
                option.hidden = option.dataset.department !== timetableDepartment.value;
            });
            if (
                timetableSemester.selectedOptions[0]?.dataset.department
                && timetableSemester.selectedOptions[0].dataset.department !== timetableDepartment.value
            ) {
                timetableSemester.value = "";
            }
        };

        timetableDepartment.addEventListener("change", updateSemesters);
        updateSemesters();
    }

    document.querySelectorAll('form[method="POST"]').forEach((form) => {
        form.addEventListener("submit", () => {
            const button = form.querySelector('button[type="submit"]');
            if (button && form.checkValidity()) {
                button.disabled = true;
                button.textContent = "Saving...";
            }
        });
    });

});