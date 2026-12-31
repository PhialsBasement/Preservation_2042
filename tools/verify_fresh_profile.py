"""Fresh profiles and earned player-card cosmetics: python3 -m tools.verify_fresh_profile."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from server.app import GameServices, ServerConfig
from server import paths
from server.content import ContentStore
from server.content.codec import decode
from server.grpc.services import Services
from server.grpc.schema import inventory as shape
from server.grpc.routing import RpcError
from server.model import Session, World
from server.model.player import Loadout, LoadoutSlot
from server.model.careers import CareerStore

ROOT = Path(__file__).resolve().parent.parent


class FreshProfiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.content = ContentStore()
        cls.content.load(ROOT / 'data/content.bfa')

    def setUp(self):
        self.services = Services(content=self.content)
        self.career = self.services.careers.fresh()
        self.session = Session(career=self.career)
        self.inventory = self.services.inventory

    def ids(self):
        return {shape.InventoryItem.read(raw).item_id
                for raw in self.inventory._progress_items(self.career)}

    def record(self, source):
        return next(r for r in self.content.list('items_progress')
                    if decode('items_progress', r.payload).get('sources').get(source) is not None)

    def test_fresh_rank_wallet_and_licenses_have_no_reference_progress(self):
        self.assertEqual((self.career.rank, self.career.experience), (1, 0))
        self.assertTrue(all(v == 0 for k, v in self.career.wallet.items() if k != 'PREMIUM'))
        self.assertEqual({x.name for x in self.career.licenses},
                         {'kingston_gating_int', 'standard-edition-license'})
        self.assertTrue(all(x.expires_at == 0 for x in self.career.licenses))

    def test_new_card_excludes_all_gated_rewards(self):
        owned = self.ids()
        self.assertEqual(len(owned), 9)
        for record in self.content.list('items_progress'):
            source = decode('items_progress', record.payload).get('sources')
            self.assertEqual(record.identifier in owned, source.get('unknown') is not None)
        # Check the actual inventory response as well as the model helper.
        response = self.inventory.player_inventory(self.session, 1)
        player = shape.PlayerInventory.read(shape.GetPlayerInventoryResponse.read(response.to_bytes()).inventory)
        progress = shape.InventoryProgress.read(player.progress)
        self.assertEqual({shape.InventoryItem.read(raw).item_id for raw in progress.items}, owned)

    def test_rank_reward_unlocks_at_required_rank(self):
        record = self.record('rank')
        required = decode('items_progress', record.payload).get('sources').get('rank').get('rank_level')
        self.career.rank = required - 1
        self.assertNotIn(record.identifier, self.ids())
        self.career.rank = required
        self.assertIn(record.identifier, self.ids())

    def test_quest_grant_is_specific_to_the_career(self):
        record = self.record('quest')
        self.assertNotIn(record.identifier, self.ids())
        self.career.owned_items.append(record.identifier)
        self.assertIn(record.identifier, self.ids())
        other = self.services.careers.fresh()
        self.assertNotIn(record.identifier, {shape.InventoryItem.read(raw).item_id
                         for raw in self.inventory._progress_items(other)})

    def test_completed_quest_unlocks_card_reward(self):
        record = self.record('quest')
        quest = decode('items_progress', record.payload).get('sources').get('quest').get('quest_key')
        self.services.quests.world = World(sessions=[SimpleNamespace(state=self.session)])
        self.assertNotIn(record.identifier, self.ids())
        self.services.quests.apply_update(self.session.blaze_id, '', quest, {}, completed=True)
        self.assertIn(record.identifier, self.ids())

    def test_gameplay_kit_does_not_add_items_to_card_inventory(self):
        item = self.content.list('items')[0].identifier
        self.career.loadouts['weapon'] = Loadout('weapon', groups=[[LoadoutSlot(0, item)]])
        self.assertNotIn(item, self.ids())
        self.assertEqual(len(self.ids()), 9)

    def test_equipped_locked_item_does_not_grant_it(self):
        locked = self.record('quest').identifier
        kit = Loadout('card', groups=[[LoadoutSlot(0, locked)]])
        self.career.loadouts['card'] = kit
        self.career.progress_loadout_id = 'card'
        self.assertNotIn(locked, self.ids())
        view = self.inventory._card_loadout(self.career)
        self.assertEqual(view.groups, [[]])
        self.assertEqual(kit.groups[0][0].item_id, locked)
        request = shape.UpdateLoadoutItemsRequest.read(shape.UpdateLoadoutItemsRequest.build(
            update=shape.UpdateLoadoutItemsBody.build(loadout_id='card', groups=[
                shape.LoadoutGroup.build(slots=[shape.LoadoutSlot.build(slot_index=0, item_id=locked)])])).to_bytes())
        with self.assertRaises(RpcError):
            self.inventory.update_loadout_items(self.session, request)
        self.career.owned_items.append(locked)
        self.inventory.update_loadout_items(self.session, request)
        self.assertIn(locked, self.ids())

    def test_reference_profile_remains_explicit(self):
        reference = self.services.careers.reference()
        self.assertEqual(len(self.inventory._progress_items(reference)), 234)
        self.assertEqual(self.career.wallet['S10_PROGRESSION'], 0)

    def test_new_username_skips_orphaned_save_but_existing_owner_keeps_it(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            store = CareerStore(folder / 'careers')
            old = self.services.careers.fresh()
            old.rank = 11
            old.touch()
            base = Session().blaze_id
            store.save(base, old)
            config = ServerConfig(schema_path=paths.need_schema(),
                cert_path=ROOT / 'data/server.crt', key_path=ROOT / 'data/server.key',
                careers_path=store.path, players_path=folder / 'players.json', quiet=True)
            app = GameServices(config)
            entry = app.world.players.bind('local:new', 'LOCAL', 0, 'New')
            self.assertNotEqual(entry['persona_id'], base)
            self.assertEqual(store.load(base).rank, 11)
            app.world.players.accounts['local:existing'] = {
                'name': 'Existing', 'persona_id': base, 'nucleus_id': 1, 'slot': 0}
            self.assertEqual(app.world.players.bind('local:existing', 'LOCAL', 2)['persona_id'], base)


if __name__ == '__main__':
    unittest.main()
