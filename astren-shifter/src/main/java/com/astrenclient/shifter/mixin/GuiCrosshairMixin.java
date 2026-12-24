package com.astrenclient.shifter.mixin;

import com.astrenclient.shifter.ShifterClient;
import net.minecraft.client.gui.Gui;
import net.minecraft.client.gui.GuiGraphicsExtractor;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/**
 * Fallback crosshair suppression mixin (Fabric 26.4 uses HudElementRegistry.replaceElement).
 */
@Mixin(Gui.class)
public final class GuiCrosshairMixin {
    @Inject(method = "renderCrosshair", at = @At("HEAD"), cancellable = true, require = 0)
    private void astrenShifter$suppressVanillaCrosshair(GuiGraphicsExtractor guiGraphics, CallbackInfo ci) {
        if (ShifterClient.get().isModuleEnabled("crosshair")) {
            ci.cancel();
        }
    }
}
