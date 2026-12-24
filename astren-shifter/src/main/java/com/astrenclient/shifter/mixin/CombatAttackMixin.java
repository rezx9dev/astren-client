package com.astrenclient.shifter.mixin;

import com.astrenclient.shifter.ShifterClient;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.MultiPlayerGameMode;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.Vec3;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/**
 * Records exact AABB surface attack hit distance (Reach) and consecutive hit streaks (Combo).
 */
@Mixin(MultiPlayerGameMode.class)
public final class CombatAttackMixin {
    @Inject(method = "attack", at = @At("HEAD"), require = 0)
    private void astrenShifter$onAttack(Player player, Entity target, CallbackInfo ci) {
        if (player == null || target == null) return;
        Minecraft mc = Minecraft.getInstance();
        if (mc.player == null || player != mc.player) return;
        ShifterClient client = ShifterClient.get();
        if (!client.isModuleEnabled("reach") && !client.isModuleEnabled("combo")) return;
        Vec3 eye = player.getEyePosition();
        AABB box = target.getBoundingBox();
        double cx = Math.max(box.minX, Math.min(eye.x, box.maxX));
        double cy = Math.max(box.minY, Math.min(eye.y, box.maxY));
        double cz = Math.max(box.minZ, Math.min(eye.z, box.maxZ));
        double dx = eye.x - cx, dy = eye.y - cy, dz = eye.z - cz;
        double dist = Math.sqrt(dx * dx + dy * dy + dz * dz);
        client.combat().recordAttackHit(target.getId(), dist, System.currentTimeMillis());
    }
}
