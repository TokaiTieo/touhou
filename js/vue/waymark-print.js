import { defineComponent } from '../vendor/vue.esm-browser.prod.js';

// The nearby caption is the accessible label. Only a server-issued reference
// can select a fragment in this local, self-contained sheet.
export const WaymarkPrint = defineComponent({
    name: 'WaymarkPrint',
    props: { stamp: { type: String, required: true } },
    template: `
        <svg class="wm-cut" :data-print="stamp" viewBox="0 0 160 160" aria-hidden="true" focusable="false">
            <use :href="'/static/ui/waymark-prints.svg#' + stamp" />
        </svg>
    `
});
