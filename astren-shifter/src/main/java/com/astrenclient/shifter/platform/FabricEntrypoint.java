package com.astrenclient.shifter.platform;

import com.astrenclient.shifter.ShifterClient;
import com.astrenclient.shifter.core.ShifterModule;
import com.astrenclient.shifter.render.HudEditorScreen;
import com.astrenclient.shifter.render.HudOverlayRenderer;
import com.astrenclient.shifter.render.ShifterMenuScreen;
import net.fabricmc.api.ClientModInitializer;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.fabricmc.fabric.api.client.keymapping.v1.KeyMappingContext;
import net.fabricmc.fabric.api.client.keymapping.v1.KeyMappingHelper;
import net.fabricmc.fabric.api.client.rendering.v1.hud.HudElementRegistry;
import net.fabricmc.fabric.api.client.rendering.v1.hud.VanillaHudElements;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.Minecraft;
import net.minecraft.resources.Identifier;
import com.mojang.blaze3d.platform.InputConstants;

/**
 * Fabric client entrypoint for AstrenShifter (Minecraft 26.4 + Fabric API 0.170+).
 */
public final class FabricEntrypoint implements ClientModInitializer {
    private static final KeyMapping.Category CATEGORY =
        KeyMapping.Category.register(Identifier.fromNamespaceAndPath("astren_shifter", "general"));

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

        openMenuKey = KeyMappingHelper.registerKeyMapping(
            new KeyMapping("key.astren_shifter.menu", InputConstants.KEY_RSHIFT, CATEGORY),
            KeyMappingContext.IN_GAME
        );
        zoomKey = KeyMappingHelper.registerKeyMapping(
            new KeyMapping("key.astren_shifter.zoom", InputConstants.KEY_C, CATEGORY),
            KeyMappingContext.IN_GAME
        );
        toggleSprintKey = KeyMappingHelper.registerKeyMapping(
            new KeyMapping("key.astren_shifter.togglesprint", InputConstants.KEY_I, CATEGORY),
            KeyMappingContext.IN_GAME
        );
        toggleSneakKey = KeyMappingHelper.registerKeyMapping(
            new KeyMapping("key.astren_shifter.togglesneak", InputConstants.KEY_K, CATEGORY),
            KeyMappingContext.IN_GAME
        );
        freelookKey = KeyMappingHelper.registerKeyMapping(
            new KeyMapping("key.astren_shifter.freelook", InputConstants.KEY_LALT, CATEGORY),
            KeyMappingContext.IN_GAME
        );

        ClientTickEvents.START_CLIENT_TICK.register(this::onStartClientTick);
        ClientTickEvents.END_CLIENT_TICK.register(this::onClientTick);

        HudElementRegistry.addLast(
            Identifier.fromNamespaceAndPath("astren_shifter", "hud"),
            guiGraphics -> HudOverlayRenderer.render(guiGraphics, Minecraft.getInstance())
        );

        HudElementRegistry.replaceElement(
            VanillaHudElements.CROSSHAIR,
            original -> guiGraphics -> {
                if (!ShifterClient.get().isModuleEnabled("crosshair")) {
                    original.extractRenderState(guiGraphics);
                }
            }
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
        boolean screenOpen = mc.gui != null && mc.gui.screen() != null;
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
        // Windows/IME fallback: direct physical Right-Shift rising-edge check when using default/unbound key.
        boolean rshiftDown = mc.getWindow() != null
            && InputConstants.isKeyDown(mc.getWindow(), InputConstants.KEY_RSHIFT);
        boolean rshiftEdge = rshiftDown && !rshiftWasDown;
        rshiftWasDown = rshiftDown;
        boolean screenOpen = mc.gui != null && mc.gui.screen() != null;
        if (!triggerOpen && rshiftEdge && !screenOpen
            && (openMenuKey.isDefault() || openMenuKey.isUnbound())) {
            triggerOpen = true;
        }
        Object curScreen = mc.gui != null ? mc.gui.screen() : null;
        ShifterMenuScreen.syncOpenFromScreen(curScreen);
        HudEditorScreen.syncOpenFromScreen(curScreen);
        if (triggerOpen && !ShifterMenuScreen.isOpen() && !HudEditorScreen.isOpen()) {
            mc.setScreenAndShow(new ShifterMenuScreen());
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
                double rawTarget = fb != null ? fb.doubleSetting("gamma", 15.0) : 15.0;
                double target = Math.max(0.0, Math.min(1.0, rawTarget));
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
