package com.astrenclient.shifter.platform;

import com.astrenclient.shifter.ShifterClient;
import com.astrenclient.shifter.core.ShifterModule;
import com.astrenclient.shifter.render.HudEditorScreen;
import com.astrenclient.shifter.render.HudOverlayRenderer;
import com.astrenclient.shifter.render.ShifterMenuScreen;
import net.fabricmc.api.ClientModInitializer;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.fabricmc.fabric.api.client.keybinding.v1.KeyBindingHelper;
import net.fabricmc.fabric.api.client.rendering.v1.HudRenderCallback;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.Minecraft;
import org.lwjgl.glfw.GLFW;

/**
 * Fabric client entrypoint for AstrenShifter (Minecraft 1.20.0 – 1.21.x).
 */
public final class FabricEntrypoint implements ClientModInitializer {
    private KeyMapping openMenuKey;
    private KeyMapping zoomKey;
    private KeyMapping toggleSprintKey;
    private KeyMapping toggleSneakKey;
    private KeyMapping freelookKey;
    private Double savedGamma = null;
    private boolean wasApplyingSprint = false;
    private boolean wasApplyingSneak = false;
    private boolean rshiftWasDown = false;

    @Override
    public void onInitializeClient() {
        ShifterClient.init(FabricLoader.getInstance().getConfigDir());

        openMenuKey = KeyBindingHelper.registerKeyBinding(new KeyMapping(
            "key.astren_shifter.menu", GLFW.GLFW_KEY_RIGHT_SHIFT, "category.astren_shifter"
        ));
        zoomKey = KeyBindingHelper.registerKeyBinding(new KeyMapping(
            "key.astren_shifter.zoom", GLFW.GLFW_KEY_C, "category.astren_shifter"
        ));
        toggleSprintKey = KeyBindingHelper.registerKeyBinding(new KeyMapping(
            "key.astren_shifter.togglesprint", GLFW.GLFW_KEY_I, "category.astren_shifter"
        ));
        toggleSneakKey = KeyBindingHelper.registerKeyBinding(new KeyMapping(
            "key.astren_shifter.togglesneak", GLFW.GLFW_KEY_K, "category.astren_shifter"
        ));
        freelookKey = KeyBindingHelper.registerKeyBinding(new KeyMapping(
            "key.astren_shifter.freelook", GLFW.GLFW_KEY_LEFT_ALT, "category.astren_shifter"
        ));

        ClientTickEvents.START_CLIENT_TICK.register(this::onStartClientTick);
        ClientTickEvents.END_CLIENT_TICK.register(this::onClientTick);
        HudRenderCallback.EVENT.register((drawContext, tickDelta) ->
            HudOverlayRenderer.render(drawContext, Minecraft.getInstance())
        );
    }

    private void onStartClientTick(Minecraft mc) {
        ShifterClient client = ShifterClient.get();
        ShifterModule tsMod = client.config().registry.get("togglesprint");
        boolean allowSneak = client.isModuleEnabled("togglesprint")
            && tsMod != null
            && tsMod.boolSetting("toggle_sneak", false);
        applySprintAndSneak(mc, client, allowSneak);
    }

    private void applySprintAndSneak(Minecraft mc, ShifterClient client, boolean allowSneak) {
        if (mc == null || mc.player == null) return;
        boolean wantSprint = client.isModuleEnabled("togglesprint") && client.isSprintToggled();
        if (wantSprint) {
            mc.options.keySprint.setDown(true);
            wasApplyingSprint = true;
        } else if (wasApplyingSprint) {
            mc.options.keySprint.setDown(false);
            wasApplyingSprint = false;
        }
        boolean screenOpen = mc.screen != null;
        boolean wantSneak = allowSneak && client.isSneakToggled() && !screenOpen;
        if (wantSneak) {
            mc.options.keyShift.setDown(true);
            wasApplyingSneak = true;
        } else if (wasApplyingSneak) {
            mc.options.keyShift.setDown(false);
            wasApplyingSneak = false;
        }
    }

    private void onClientTick(Minecraft mc) {
        ShifterClient client = ShifterClient.get();
        boolean triggerOpen = false;
        while (openMenuKey.consumeClick()) {
            triggerOpen = true;
        }
        long win = (mc.getWindow() != null) ? mc.getWindow().getWindow() : GLFW.glfwGetCurrentContext();
        boolean rshiftDown = win != 0L && GLFW.glfwGetKey(win, GLFW.GLFW_KEY_RIGHT_SHIFT) == GLFW.GLFW_PRESS;
        boolean rshiftEdge = rshiftDown && !rshiftWasDown;
        rshiftWasDown = rshiftDown;
        if (!triggerOpen && rshiftEdge && mc.screen == null
            && (openMenuKey.isDefault() || openMenuKey.isUnbound())) {
            triggerOpen = true;
        }
        ShifterMenuScreen.syncOpenFromScreen(mc.screen);
        HudEditorScreen.syncOpenFromScreen(mc.screen);
        if (triggerOpen && mc.screen == null && !ShifterMenuScreen.isOpen() && !HudEditorScreen.isOpen()) {
            mc.setScreen(new ShifterMenuScreen());
        }
        while (toggleSprintKey.consumeClick()) {
            if (client.isModuleEnabled("togglesprint")) {
                client.toggleSprint();
            }
        }
        ShifterModule tsMod = client.config().registry.get("togglesprint");
        boolean allowSneak = client.isModuleEnabled("togglesprint")
            && tsMod != null
            && tsMod.boolSetting("toggle_sneak", false);
        while (toggleSneakKey.consumeClick()) {
            if (allowSneak) {
                client.toggleSneak();
            }
        }
        ShifterModule flMod = client.config().registry.get("freelook");
        if (client.isModuleEnabled("freelook")) {
            boolean holdMode = flMod == null || flMod.boolSetting("hold_mode", true);
            if (holdMode) {
                client.setFreelookActive(freelookKey.isDown());
            } else {
                while (freelookKey.consumeClick()) {
                    client.setFreelookActive(!client.isFreelookActive());
                }
            }
        } else {
            client.setFreelookActive(false);
        }

        client.zoom().setZooming(client.isModuleEnabled("zoom") && zoomKey.isDown());
        applySprintAndSneak(mc, client, allowSneak);
        if (mc.player != null && mc.player.hurtTime > 0) {
            client.combat().recordDamageTaken();
        }
        try {
            if (client.isModuleEnabled("fullbright")) {
                ShifterModule fb = client.config().registry.get("fullbright");
                double target = Math.max(0.0, Math.min(1.0, fb != null ? fb.doubleSetting("gamma", 15.0) : 15.0));
                if (savedGamma == null) {
                    savedGamma = mc.options.gamma().get();
                }
                if (Math.abs(mc.options.gamma().get() - target) > 0.05) {
                    mc.options.gamma().set(target);
                }
            } else if (savedGamma != null) {
                mc.options.gamma().set(savedGamma);
                savedGamma = null;
            }
        } catch (Exception ignored) {
        }
    }
}
