// Use inside locator.evaluate on controls with an opaque background.
export function textContrast(element, surfaceSelector) {
    const rgb = value => (value.match(/[\d.]+/g) || []).slice(0, 3).map(Number);
    const luminance = color => rgb(color).reduce((sum, channel, index) => {
        const v = channel / 255;
        return sum + (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4) * [0.2126, 0.7152, 0.0722][index];
    }, 0);
    const ratio = (foreground, background) => {
        const values = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
        return (values[0] + 0.05) / (values[1] + 0.05);
    };
    const surface = surfaceSelector ? document.querySelector(surfaceSelector) : element;
    return ratio(getComputedStyle(element).color, getComputedStyle(surface).backgroundColor);
}
