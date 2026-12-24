package com.astrenclient.shifter.mixin;

import com.astrenclient.shifter.ShifterClient;
import net.minecraft.client.Minecraft;
import net.minecraft.client.MouseHandler;
import org.lwjgl.glfw.GLFW;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/**
 * Captures raw LMB/RMB clicks for zero-allocation CPS tracking and scroll-wheel zoom (MC 1.20–1.21).
 */
@Mixin(MouseHandler.class)
public final class MouseClickMixin {
    @Inject(method = "onPress", at = @At("HEAD"), require = 0)
    private void astrenShifter$onMousePress(long window, int button, int action, int mods, CallbackInfo ci) {
        if (action != GLFW.GLFW_PRESS) return;
        Minecraft mc = Minecraft.getInstance();
        if (mc != null && mc.screen != null) return;
        ShifterClient client = ShifterClient.get();
        if (button == GLFW.GLFW_MOUSE_BUTTON_LEFT) {
            client.cps().recordLeftClick();
        } else if (button == GLFW.GLFW_MOUSE_BUTTON_RIGHT) {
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
