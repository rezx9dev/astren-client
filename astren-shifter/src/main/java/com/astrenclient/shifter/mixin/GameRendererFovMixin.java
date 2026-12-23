package com.astrenclient.shifter.mixin;

import com.astrenclient.shifter.ShifterClient;
import net.minecraft.client.renderer.GameRenderer;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/**
 * Applies smooth exponential camera zoom multiplier to rendered FOV (MC 26.4 float getFov).
 */
@Mixin(GameRenderer.class)
public final class GameRendererFovMixin {
    @Inject(method = "getFov", at = @At("RETURN"), cancellable = true, require = 0)
    private void astrenShifter$applySmoothZoom(CallbackInfoReturnable<Float> cir) {
        ShifterClient client = ShifterClient.get();
        if (!client.isModuleEnabled("zoom")) return;
        Float base = cir.getReturnValue();
        if (base == null) return;
        double zoomed = client.zoom().applyToFov(base.doubleValue(), 0.016f);
        if (Math.abs(zoomed - base.doubleValue()) > 0.01) {
            cir.setReturnValue((float) zoomed);
        }
    }
}
