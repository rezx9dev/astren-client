package com.astrenclient.shifter.mixin;

import com.astrenclient.shifter.ShifterClient;
import net.minecraft.client.Minecraft;
import net.minecraft.client.MouseHandler;
import net.minecraft.client.input.MouseButtonInfo;
import com.mojang.blaze3d.platform.InputConstants;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/**
 * Captures raw LMB/RMB clicks for zero-allocation CPS tracking and scroll-wheel zoom.
 */
@Mixin(MouseHandler.class)
public final class MouseClickMixin {
    @Inject(method = "onButton", at = @At("HEAD"), require = 0)
    private void astrenShifter$onMouseButton(long window, MouseButtonInfo buttonInfo, int action, CallbackInfo ci) {
        if (action != InputConstants.PRESS || buttonInfo == null) return;
        Minecraft mc = Minecraft.getInstance();
        if (mc != null && mc.screen != null) return;
        int button = buttonInfo.button();
        ShifterClient client = ShifterClient.get();
        if (button == InputConstants.MOUSE_BUTTON_LEFT) {
            client.cps().recordLeftClick();
        } else if (button == InputConstants.MOUSE_BUTTON_RIGHT) {
            client.cps().recordRightClick();
        }
    }

    @Inject(method = "onScroll", at = @At("HEAD"), cancellable = true, require = 0)
    private void astrenShifter$onMouseScroll(long window, double horizontal, double vertical, CallbackInfo ci) {
        Minecraft mc = Minecraft.getInstance();
        if (mc != null && mc.screen != null) return;
        ShifterClient client = ShifterClient.get();
        if (client.isModuleEnabled("zoom") && client.zoom().isZooming()) {
            client.zoom().adjustScroll(vertical);
            ci.cancel();
        }
    }
}
