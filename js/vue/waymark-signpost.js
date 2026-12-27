import { defineComponent } from '../vendor/vue.esm-browser.prod.js';
import { InkPortrait } from './lantern-album.js';

export const Signpost = defineComponent({
    name: 'Signpost',
    components: { InkPortrait },
    props: { post:Object, scene:String },
    template: `
        <article class="wm-post" aria-label="双面路牌">
            <div class="wm-post-title">
                <svg width="58" height="64" viewBox="0 0 74 80" aria-hidden="true">
                    <g stroke="#613e31" stroke-width="2.2" stroke-linejoin="round">
                        <path fill="#af7348" d="M34 75 30 8 38 3 43 8 42 75Z"/>
                        <path fill="#ddaf70" d="m31 9 7-5 1 69-4 1z" stroke="none"/>
                        <path fill="#fae4b8" d="m5 18 51-7 14 8-10 13-51 6z"/>
                        <path fill="#55a997" d="m68 42-51-5-14 9 11 12 51 5z"/>
                        <path d="m15 25 30-4m-29 9 21-3m18-8 4 3-3 4" stroke-linecap="round" fill="none"/>
                        <path d="m55 50-26-3m25 8-20-2m-15-9-4 3 3 4" stroke="#0d434e" stroke-linecap="round" fill="none"/>
                    </g>
                </svg>
                <div><h3>双面路牌 · {{ scene }}</h3>
                    <small>抵达和离开都能省力。每趟凭路牌最多减 1 点疲劳。</small>
                </div>
            </div>
            <p>{{ post.story }}</p>
            <footer>
                <div v-for="(name,i) in post.guests" :key="name">
                    <InkPortrait :name="name"/>
                    <span><b>{{ name }}</b>{{ post.tokens[i] }}</span>
                </div>
            </footer>
        </article>
    `
});
