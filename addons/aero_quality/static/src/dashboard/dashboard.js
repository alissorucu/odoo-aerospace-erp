import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { deserializeDate } from "@web/core/l10n/dates";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { Layout } from "@web/search/layout";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

export class QualityDashboard extends Component {
    static template = "aero_quality.Dashboard";
    static components = { Layout };
    static props = { ...standardActionServiceProps };

    setup() {
        this.action = useService("action");
        this.orm = useService("orm");
        this.display = { controlPanel: {} };
        this.state = useState({ data: null });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.data = await this.orm.call("aero.quality.dashboard", "get_data", []);
    }

    get hasSuppliers() {
        return this.state.data.suppliers.length > 0;
    }

    /** Widths are relative to the worst supplier, so small differences stay visible. */
    supplierWidth(supplier) {
        const worst = Math.max(...this.state.data.suppliers.map((s) => s.rate), 1);
        return `${(100 * supplier.rate) / worst}%`;
    }

    formatRate(rate) {
        const options = { style: "percent", maximumFractionDigits: 1 };
        return new Intl.NumberFormat(user.lang, options).format(rate / 100);
    }

    supplierTooltip(supplier) {
        return _t("%(rejected)s of %(lots)s lots rejected", supplier);
    }

    get trendMax() {
        return Math.max(...this.state.data.trend.map((m) => m.accepted + m.rejected), 1);
    }

    trendHeight(count) {
        return `${(100 * count) / this.trendMax}%`;
    }

    monthLabel(month) {
        return deserializeDate(month.month).toFormat("LLL");
    }

    trendTooltip(month) {
        return _t("%(accepted)s accepted, %(rejected)s rejected", month);
    }

    openKpi(kpi) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: kpi.label,
            res_model: kpi.model,
            domain: kpi.domain,
            views: [
                [false, "list"],
                [false, "form"],
            ],
        });
    }

    openSupplier(supplier) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: supplier.name,
            res_model: "aero.inspection",
            domain: [
                ["partner_id", "=", supplier.id],
                ["state", "!=", "draft"],
            ],
            views: [
                [false, "list"],
                [false, "form"],
            ],
        });
    }

    openRow(row) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: row.model,
            res_id: row.id,
            views: [[false, "form"]],
        });
    }

    openAnalysis() {
        this.action.doAction("aero_quality.action_quality_report");
    }
}

registry.category("actions").add("aero_quality.dashboard", QualityDashboard);
