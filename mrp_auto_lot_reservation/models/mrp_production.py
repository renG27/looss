# mrp_auto_lot_reservation/models/mrp_production.py
from odoo import models, fields, api, _
from odoo.tools import float_round, float_compare
import logging

_logger = logging.getLogger(__name__)

class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    def action_auto_assign_lots(self):
        is_batch = len(self) > 1
        
        for production in self:
            # Memanggil fungsi kunci dari Modul 1
            if hasattr(production, '_precision_action_assign'):
                production._precision_action_assign()
            else:
                production.action_assign()

            reserved_msgs = []
            missing_msgs = []
            moves_to_transfer = [] 
            pr_lines_data = []     
            
            warehouse = production.picking_type_id.warehouse_id
            main_loc = warehouse.lot_stock_id
            pre_prod_loc = production.location_src_id
            
            # RADAR OTW PRESISI TINGGI (SPB)
            product_ids = production.move_raw_ids.mapped('product_id.id')
            active_moves_otw = self.env['stock.move'].search([
                ('picking_id.origin', '=', production.name),
                ('picking_id.location_dest_id', '=', pre_prod_loc.id),
                ('picking_id.state', 'not in', ('done', 'cancel')),
                ('state', 'not in', ('done', 'cancel', 'draft')), 
                ('product_id', 'in', product_ids)
            ])
            existing_pickings = active_moves_otw.mapped('picking_id')
            
            # --- TAMBAHAN: RADAR PR AKTIF ---
            # Mencari PR yang sudah pernah dibuat untuk MO ini
            existing_pr_lines = self.env['purchase.request.line'].search([
                ('request_id.origin', '=', production.name),
                ('request_id.state', 'not in', ('rejected', 'done'))
            ])
            pr_qty_map = {}
            for pr_line in existing_pr_lines:
                pr_qty_map[pr_line.product_id.id] = pr_qty_map.get(pr_line.product_id.id, 0.0) + pr_line.product_qty
            # --------------------------------
            
            for move in production.move_raw_ids.filtered(lambda m: m.state not in ('done', 'cancel') and m.product_id.type == 'product'):
                rounding = move.product_uom.rounding 
                butuh_bersih = float_round(move.product_uom_qty, precision_rounding=rounding)
                dapat_bersih = float_round(move.reserved_availability, precision_rounding=rounding)
                kurang_bersih = float_round(butuh_bersih - dapat_bersih, precision_rounding=rounding)
                str_dapat = "{:g}".format(dapat_bersih)
                code = f"[{move.product_id.default_code}] " if move.product_id.default_code else ""
                
                if dapat_bersih > 0 and not is_batch:
                    reserved_msgs.append(f"✓ {code}{move.product_id.name}: Ter-reserve {str_dapat} {move.product_uom.name}")
                
                if kurang_bersih > 0:
                    on_the_way_fisik = sum(m.product_uom_qty for m in active_moves_otw if m.product_id.id == move.product_id.id)
                    on_the_way_bersih = float_round(on_the_way_fisik, precision_rounding=rounding)
                    kurang_net = float_round(kurang_bersih - on_the_way_bersih, precision_rounding=rounding)
                    str_kurang_net = "{:g}".format(kurang_net)
                    
                    if kurang_net > 0:
                        # PUSH DEMAND: Minta full ke Gudang via SPB!
                        bisa_transfer_bersih = kurang_net 
                        
                        moves_to_transfer.append((0, 0, {
                            'name': move.product_id.display_name,
                            'product_id': move.product_id.id,
                            'product_uom_qty': bisa_transfer_bersih,
                            'product_uom': move.product_uom.id,
                            'location_id': main_loc.id,
                            'location_dest_id': pre_prod_loc.id,
                            'group_id': production.procurement_group_id.id,
                            'origin': production.name,
                        }))
                            
                        # Hitung PR HANYA jika fisik gudang kurang
                        quants_main = self.env['stock.quant'].search([
                            ('product_id', '=', move.product_id.id),
                            ('location_id', 'child_of', main_loc.id)
                        ])
                        free_di_pusat_fisik = sum(q.quantity - q.reserved_quantity for q in quants_main)
                        free_di_pusat_bersih = float_round(free_di_pusat_fisik, precision_rounding=rounding)
                        
                        butuh_beli = float_round(kurang_net - free_di_pusat_bersih, precision_rounding=rounding)
                        
                        # --- IMPLEMENTASI PENGURANGAN BERDASARKAN PR YANG SUDAH ADA ---
                        sudah_di_pr = pr_qty_map.get(move.product_id.id, 0.0)
                        butuh_beli_final = float_round(butuh_beli - sudah_di_pr, precision_rounding=rounding)
                        
                        if butuh_beli_final < 0: butuh_beli_final = 0.0
                        
                        if butuh_beli_final > 0:
                            pr_lines_data.append({
                                'product_id': move.product_id.id,
                                'name': move.product_id.display_name,
                                'qty': butuh_beli_final,
                                'uom_id': move.product_uom.id,
                            })

                        if not is_batch:
                            msg = f"⚠️ {code}{move.product_id.name}: Kurang {str_kurang_net} {move.product_uom.name}"
                            str_bisa_transfer = "{:g}".format(bisa_transfer_bersih)
                            str_butuh_beli_final = "{:g}".format(butuh_beli_final)
                            str_sudah_pr = "{:g}".format(sudah_di_pr)
                            
                            if free_di_pusat_bersih >= kurang_net:
                                msg += f" (Minta {str_bisa_transfer} via SPB - STOK GUDANG AMAN)"
                            else:
                                msg += f" (Minta {str_bisa_transfer} via SPB, Gudang punya {free_di_pusat_bersih}."
                                if sudah_di_pr > 0:
                                    msg += f" Sudah di PR: {str_sudah_pr}."
                                if butuh_beli_final > 0:
                                    msg += f" Buat PR BARU: {str_butuh_beli_final})"
                                else:
                                    msg += " PR SUDAH CUKUP)"
                                
                            missing_msgs.append(msg)

            spb_aktif_names = existing_pickings.mapped('name')
            spb_info = ""
            if spb_aktif_names:
                spb_info = "🚚 SPB AKTIF (MENUNGGU GUDANG):\n"
                for spb_name in spb_aktif_names:
                    spb_info += f"  -> {spb_name}\n"
                spb_info += "\n"

            if moves_to_transfer or pr_lines_data:
                if is_batch:
                    batch_action = self.env.context.get('batch_action', 'both')
                    if moves_to_transfer and batch_action in ['spb_only', 'both']:
                        picking_type = self.env['stock.picking.type'].search([('name', '=', 'SPB'), ('warehouse_id', '=', warehouse.id)], limit=1)
                        if not picking_type:
                            picking_type = self.env['stock.picking.type'].search([('code', '=', 'internal'), ('warehouse_id', '=', warehouse.id)], limit=1)
                        if picking_type:
                            picking = self.env['stock.picking'].create({
                                'picking_type_id': picking_type.id, 'location_id': main_loc.id, 'location_dest_id': pre_prod_loc.id,
                                'origin': production.name, 'group_id': production.procurement_group_id.id, 'move_ids_without_package': moves_to_transfer,
                            })
                            picking.action_confirm()
                            
                    if pr_lines_data and batch_action == 'both':
                        pr_lines = [(0, 0, {'product_id': p['product_id'], 'name': p['name'], 'product_qty': p['qty'], 'product_uom_id': p['uom_id']}) for p in pr_lines_data]
                        existing_pr = self.env['purchase.request'].sudo().search([
                            ('origin', '=', production.name), ('state', 'in', ['draft', 'to_approve'])
                        ], limit=1)
                        if existing_pr:
                            existing_pr.sudo().write({'line_ids': pr_lines})
                        else:
                            self.env['purchase.request'].sudo().create({
                                'requested_by': self.env.user.id, 'origin': production.name, 'description': f"Auto PR for MO {production.name}", 'line_ids': pr_lines,
                                'job_order_id': production.job_order_id.id if hasattr(production, 'job_order_id') else False,
                            })
                else:
                    final_msg = "=== RINGKASAN ASSIGN ===\n\n"
                    if reserved_msgs: final_msg += "BERHASIL TER-RESERVE:\n" + "\n".join(reserved_msgs) + "\n\n"
                    final_msg += "KEKURANGAN DI Pre-Production:\n" + "\n".join(missing_msgs) + "\n\n"
                    final_msg += spb_info
                    final_msg += "Catatan: SPB akan dibuat untuk menuntut seluruh kekurangan ke Gudang.\n"

                    moves_dict_for_wizard = [{'product_id': m[2]['product_id'], 'qty': m[2]['product_uom_qty'], 'uom_id': m[2]['product_uom']} for m in moves_to_transfer]

                    return {
                        'name': 'Status Reservasi & Tindakan',
                        'type': 'ir.actions.act_window',
                        'res_model': 'mrp.transfer.wizard',
                        'view_mode': 'form',
                        'target': 'new',
                        'context': {
                            'default_production_id': production.id,
                            'default_summary_message': final_msg,
                            'moves_to_transfer': moves_dict_for_wizard,
                            'pr_lines_data': pr_lines_data
                        }
                    }

            if not is_batch:
                if not moves_to_transfer and not pr_lines_data:
                    final_msg = "=== STATUS AMAN TERKENDALI ===\n\n"
                    final_msg += "Sistem mendeteksi tidak ada SPB atau PR baru yang perlu dibuat:\n"
                    final_msg += spb_info
                    return {
                        'name': 'Info Reservasi',
                        'type': 'ir.actions.act_window',
                        'res_model': 'mrp.transfer.wizard',
                        'view_mode': 'form',
                        'target': 'new',
                        'context': {
                            'default_production_id': production.id,
                            'default_summary_message': final_msg,
                        }
                    }        
        if is_batch:
            batch_action_name = "SPB Saja" if self.env.context.get('batch_action') == 'spb_only' else "SPB & PR"
            return {'type': 'ir.actions.client', 'tag': 'reload'}
            
        return True