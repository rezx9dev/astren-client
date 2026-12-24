package com.astrenclient.shifter.mixin;

import com.astrenclient.shifter.ShifterClient;
import net.minecraft.client.Camera;
import net.minecraft.client.renderer.GameRenderer;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/**
 * Applies smooth exponential camera zoom multiplier to rendered FOV.
 */
@Mixin(GameRenderer.class)
public final class GameRendererFovMixin {
    @Inject(method = "getFov", at = @At("RETURN"), cancellable = true, require = 0)
    private void astrenShifter$applySmoothZoom(Camera camera, float partialTick, boolean useFOVSetting, CallbackInfoReturnable<Double> cir) {
        ShifterClient client = ShifterClient.get();
        if (!client.isModuleEnabled("zoom")) return;
        Double base = cir.getReturnValue();
        // Unboxing a null boxed return would NPE inside the mixin and hard-crash the
        // game; treat it as "no FOV to modify" instead.
        if (base == null) return;
        double zoomed = client.zoom().applyToFov(base, 0.016f);
        if (Math.abs(zoomed - base) > 0.01) {
            cir.setReturnValue(zoomed);
        }
    }
}
